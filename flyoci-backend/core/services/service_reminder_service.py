"""Send service-wise reminder emails once per application after delay_days."""

from __future__ import annotations

import logging
from datetime import timedelta
from html import escape

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from core.currency_helper import to_major_units
from core.email_branding import (
    format_email_datetime,
    format_email_money,
    get_frontend_base_url,
    render_email_html,
)
from core.models import Application, ServiceReminder, ServiceReminderSendLog
from core.services.email_delivery_log_service import send_tracked_email

logger = logging.getLogger(__name__)


def _customer_name(application: Application) -> str:
    user = application.user
    if not user:
        return "Customer"
    name = f"{getattr(user, 'first_name', '') or ''} {getattr(user, 'last_name', '') or ''}".strip()
    return name or (getattr(user, "email", None) or "Customer")


def _application_placeholders(application: Application) -> dict[str, str]:
    currency = str(getattr(settings, "AUDIT_CURRENCY", "GBP") or "GBP")
    amount_due_major = to_major_units(int(application.amount_due_pence or 0), currency)
    amount_due = format_email_money(amount_due_major, currency=currency)
    reference = (application.reference_number or "").strip() or "—"
    file_number = (application.file_number or application.reference_number or "").strip() or "—"
    service_name = getattr(application.service, "service_name", None) or ""
    customer_name = _customer_name(application)
    sent_at = format_email_datetime()

    return {
        "reference_number": reference,
        "file_number": file_number,
        "service_name": service_name,
        "customer_name": customer_name,
        "amount_due": amount_due,
        "sent_at": sent_at,
        "time": sent_at,
    }


def _apply_placeholders(template: str, values: dict[str, str]) -> str:
    text = template or ""
    for key, value in values.items():
        text = text.replace("{" + key + "}", value)
    return text


def _body_to_html(plain: str) -> str:
    paragraphs = [part.strip() for part in (plain or "").split("\n\n") if part.strip()]
    if not paragraphs:
        return "<p></p>"
    chunks: list[str] = []
    for paragraph in paragraphs:
        lines = "<br/>".join(escape(line) for line in paragraph.split("\n"))
        chunks.append(f"<p>{lines}</p>")
    return "".join(chunks)


def _details_card_html(values: dict[str, str]) -> str:
    rows = [
        ("File number", values.get("file_number") or "—"),
        ("Reference", values.get("reference_number") or "—"),
        ("Amount due", values.get("amount_due") or "—"),
        ("Sent", values.get("sent_at") or "—"),
    ]
    parts: list[str] = []
    for index, (label, value) in enumerate(rows):
        border = "" if index == 0 else "border-top:1px solid #e8f0f8;"
        parts.append(
            "<tr>"
            f'<td style="padding:12px 16px;background:#f7fbff;font-size:13px;color:#627d98;width:42%;{border}">{escape(label)}</td>'
            f'<td style="padding:12px 16px;font-size:15px;font-weight:700;color:#041020;{border}">{escape(value)}</td>'
            "</tr>"
        )
    return (
        '<table cellpadding="0" cellspacing="0" style="width:100%;margin:20px 0;border:1px solid #dce7f8;border-radius:12px;overflow:hidden;">'
        f"{''.join(parts)}"
        "</table>"
    )


def _send_one(reminder: ServiceReminder, application: Application) -> bool:
    user = application.user
    email = (getattr(user, "email", None) or "").strip()
    if not email:
        logger.info(
            "Skipping reminder %s for application %s — no customer email",
            reminder.id,
            application.id,
        )
        return False

    try:
        from core.views import _refresh_unpaid_pricing_snapshot

        application = _refresh_unpaid_pricing_snapshot(application)
    except Exception:
        logger.exception("Failed to refresh pricing snapshot for reminder application %s", application.id)

    values = _application_placeholders(application)
    subject = _apply_placeholders(reminder.email_subject, values)
    plain = _apply_placeholders(reminder.email_body, values)

    # Payment reminders must open the payment page; other reminders resume upload.
    cta_label = "Upload / continue"
    try:
        from core.views import _build_service_payment_url, _build_service_upload_url

        unpaid = not (
            bool(getattr(application, "payment_confirmed", False))
            or str(getattr(application, "full_payment_status", "") or "").strip().lower() == "paid"
        )
        amount_due = int(getattr(application, "amount_due_pence", 0) or 0)
        if unpaid and amount_due > 0:
            cta_url = f"{get_frontend_base_url()}{_build_service_payment_url(application)}"
            cta_label = "Pay Now"
        else:
            cta_url = f"{get_frontend_base_url()}{_build_service_upload_url(application)}"
    except Exception:
        cta_url = f"{get_frontend_base_url()}/dashboard"

    # Always append structured details so amount / file number / time are present
    # even when the admin template forgot the placeholders.
    details_plain = (
        f"\n\nFile number: {values['file_number']}\n"
        f"Reference: {values['reference_number']}\n"
        f"Amount due: {values['amount_due']}\n"
        f"Sent: {values['sent_at']}\n"
        f"Continue: {cta_url}\n"
    )
    if "{amount_due}" not in (reminder.email_body or "") and "{file_number}" not in (reminder.email_body or ""):
        plain = f"{plain.rstrip()}{details_plain}"

    html = render_email_html(
        subject,
        f"{_body_to_html(_apply_placeholders(reminder.email_body, values))}{_details_card_html(values)}",
        cta_label=cta_label,
        cta_url=cta_url,
    )

    try:
        with transaction.atomic():
            # Claim the send slot first so concurrent beat runs don't double-send.
            ServiceReminderSendLog.objects.create(reminder=reminder, application=application)
            sent = send_tracked_email(
                subject=subject,
                message=plain,
                recipient_list=[email],
                html_message=html,
                recipient_type="customer",
                context_label=f"service_reminder:{reminder.id}",
                application_reference=values["reference_number"],
                triggered_by="system",
            )
            if not sent:
                raise RuntimeError("send_tracked_email returned 0")
    except IntegrityError:
        # Already logged for this reminder × application.
        return False
    except Exception:
        logger.exception(
            "Failed to send reminder %s for application %s",
            reminder.id,
            application.id,
        )
        ServiceReminderSendLog.objects.filter(reminder=reminder, application=application).delete()
        return False

    return True


def run_service_reminders() -> dict:
    """Find due applications for active reminders and email each once."""
    now = timezone.now()
    reminders = list(
        ServiceReminder.objects.filter(is_active=True)
        .select_related("service")
        .order_by("service_id", "display_order", "id")
    )
    sent = 0
    skipped = 0
    considered = 0

    for reminder in reminders:
        cutoff = now - timedelta(days=reminder.delay_days)
        already_sent_ids = ServiceReminderSendLog.objects.filter(reminder=reminder).values_list(
            "application_id", flat=True
        )
        apps = (
            Application.objects.filter(service_id=reminder.service_id, created_at__lte=cutoff)
            .exclude(id__in=already_sent_ids)
            .select_related("user", "service")
            .order_by("id")
        )
        for application in apps.iterator(chunk_size=100):
            considered += 1
            if _send_one(reminder, application):
                sent += 1
            else:
                skipped += 1

    return {
        "status": "ok",
        "reminders": len(reminders),
        "considered": considered,
        "sent": sent,
        "skipped": skipped,
    }
