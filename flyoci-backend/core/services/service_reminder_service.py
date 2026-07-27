"""Send service-wise reminder emails once per application after delay_days."""

from __future__ import annotations

import logging
from datetime import timedelta
from html import escape

from django.db import IntegrityError, transaction
from django.utils import timezone

from core.email_branding import render_email_html
from core.models import Application, ServiceReminder, ServiceReminderSendLog
from core.services.email_delivery_log_service import send_tracked_email

logger = logging.getLogger(__name__)


def _customer_name(application: Application) -> str:
    user = application.user
    if not user:
        return "Customer"
    name = f"{getattr(user, 'first_name', '') or ''} {getattr(user, 'last_name', '') or ''}".strip()
    return name or (getattr(user, "email", None) or "Customer")


def _apply_placeholders(template: str, *, reference_number: str, service_name: str, customer_name: str) -> str:
    return (
        (template or "")
        .replace("{reference_number}", reference_number)
        .replace("{service_name}", service_name)
        .replace("{customer_name}", customer_name)
    )


def _body_to_html(plain: str) -> str:
    paragraphs = [part.strip() for part in (plain or "").split("\n\n") if part.strip()]
    if not paragraphs:
        return "<p></p>"
    chunks: list[str] = []
    for paragraph in paragraphs:
        lines = "<br/>".join(escape(line) for line in paragraph.split("\n"))
        chunks.append(f"<p>{lines}</p>")
    return "".join(chunks)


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

    reference = application.reference_number or ""
    service_name = getattr(application.service, "service_name", None) or ""
    customer_name = _customer_name(application)

    subject = _apply_placeholders(
        reminder.email_subject,
        reference_number=reference,
        service_name=service_name,
        customer_name=customer_name,
    )
    plain = _apply_placeholders(
        reminder.email_body,
        reference_number=reference,
        service_name=service_name,
        customer_name=customer_name,
    )
    html = render_email_html(subject, _body_to_html(plain))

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
                application_reference=reference,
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
