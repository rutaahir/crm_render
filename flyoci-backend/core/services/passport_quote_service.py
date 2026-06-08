from __future__ import annotations

from decimal import Decimal
import logging

from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

from core.models import ActivityLog, AdminAlert, Application
from core.razorpay_helper import to_major_units


logger = logging.getLogger(__name__)

def _quote_amount_major_text(application: Application) -> str:
    """Return quote amount as GBP major units string."""
    amount_pence = getattr(application, "quote_amount_pence", None)
    if amount_pence is not None:
        return f"{to_major_units(int(amount_pence), 'GBP'):.2f}"
    quoted_fee = getattr(application, "quoted_fee", None)
    if quoted_fee is None:
        return "0.00"
    return f"{Decimal(quoted_fee).quantize(Decimal('0.01')):.2f}"


def _append_dashboard_notification(application: Application, category: str, subject: str, description: str, priority: str = "MEDIUM") -> bool:
    """Append an in-dashboard notification to audit logs while preventing duplicates."""
    audit_logs = application.audit_logs if isinstance(getattr(application, "audit_logs", []), list) else []
    for log in reversed(audit_logs[-30:]):
        if not isinstance(log, dict):
            continue
        if str(log.get("action") or "").strip().lower() != "admin_customer_message":
            continue
        metadata = log.get("metadata") if isinstance(log.get("metadata"), dict) else {}
        if str(metadata.get("category") or "").strip().lower() != category.lower():
            continue
        if str(metadata.get("subject") or "").strip() == subject:
            return False

    audit_logs.append(
        {
            "timestamp": timezone.now().isoformat(),
            "action": "admin_customer_message",
            "actor": "system:passport_quote",
            "metadata": {
                "subject": subject,
                "description": description,
                "category": category,
                "priority": priority,
            },
        }
    )
    application.audit_logs = audit_logs
    return True


def _upsert_followup_alert(application: Application, title: str, message: str, key_suffix: str = "quote_needed") -> AdminAlert:
    """Create or update a follow-up required alert for a passport renewal application."""
    now_ts = timezone.now()
    key = f"passport:followup:{key_suffix}:{application.id}"
    alert, created = AdminAlert.objects.get_or_create(
        key=key,
        defaults={
            "alert_type": "follow_up_required",
            "severity": "medium",
            "status": "open",
            "title": title,
            "message": message,
            "source_reference": application.reference_number,
            "metadata": {
                "application_id": application.id,
                "service_type": "passport_renewal",
                "notify_roles": ["admin", "ops_manager"],
            },
            "occurrences": 1,
            "first_seen_at": now_ts,
            "last_seen_at": now_ts,
        },
    )
    if created:
        return alert

    alert.alert_type = "follow_up_required"
    alert.severity = "medium"
    alert.title = title
    alert.message = message
    alert.source_reference = application.reference_number
    alert.metadata = {
        "application_id": application.id,
        "service_type": "passport_renewal",
        "notify_roles": ["admin", "ops_manager"],
    }
    alert.last_seen_at = now_ts
    alert.occurrences = (alert.occurrences or 0) + 1
    if alert.status in {"resolved", "dismissed"}:
        alert.status = "open"
        alert.acknowledged_at = None
        alert.resolved_at = None
        alert.resolved_by = None
    alert.save(
        update_fields=[
            "alert_type",
            "severity",
            "title",
            "message",
            "source_reference",
            "metadata",
            "last_seen_at",
            "occurrences",
            "status",
            "acknowledged_at",
            "resolved_at",
            "resolved_by",
            "updated_at",
        ]
    )
    return alert


def resolve_passport_followup_alert(application: Application) -> int:
    """Resolve all open follow-up required alerts for a passport renewal case."""
    now_ts = timezone.now()
    updated = AdminAlert.objects.filter(
        alert_type="follow_up_required",
        source_reference=application.reference_number,
        status__in=["open", "acknowledged", "dismissed"],
    ).update(status="resolved", resolved_at=now_ts, last_seen_at=now_ts)
    return int(updated)


def send_passport_quote_dashboard_email(application: Application) -> bool:
    """Backward-compatible helper to send quote-ready email from Django admin."""
    recipient = (getattr(application.user, "email", "") or "").strip()
    quoted_fee = getattr(application, "quoted_fee", None)
    if not recipient or quoted_fee is None:
        return False

    from core.email_branding import get_frontend_base_url, render_email_html

    frontend_base = get_frontend_base_url()
    case_ref = (application.file_number or application.reference_number or "").strip()
    dashboard_link = f"{frontend_base}/dashboard/document-audit?reference={application.reference_number}&resume=1&focusQuote=1"
    quoted_fee_major = Decimal(quoted_fee).quantize(Decimal("0.01"))

    _append_dashboard_notification(
        application,
        category="quote_ready",
        subject=f"Your FlyOCI quote is ready - {case_ref}",
        description="Your passport renewal quote is ready in your dashboard. Please log in to review and complete payment.",
        priority="HIGH",
    )
    application.save(update_fields=["audit_logs", "updated_at"])

    try:
        send_mail(
            subject=f"Your FlyOCI quote is ready - {case_ref}",
            message=(
                f"Reference: {application.reference_number}\n"
                f"File number: {case_ref}\n"
                f"Quoted fee: GBP {quoted_fee_major:.2f}\n"
                "Your passport renewal quote is now available in your dashboard.\n"
                f"Review and pay here: {dashboard_link}"
            ),
            from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
            recipient_list=[recipient],
            html_message=render_email_html(
                f"Your FlyOCI quote is ready - {case_ref}",
                (
                    "<p>Your passport renewal quote is now ready.</p>"
                    f"<p><strong>Reference:</strong> {application.reference_number}</p>"
                    f"<p><strong>File number:</strong> {case_ref}</p>"
                    f"<p><strong>Quoted fee:</strong> GBP {quoted_fee_major:.2f}</p>"
                    f"<p>Please log in to your dashboard to review and pay.</p>"
                ),
                cta_label="Review quote in dashboard",
                cta_url=dashboard_link,
            ),
            fail_silently=not settings.DEBUG,
        )
    except Exception:
        return False

    return True


def notify_customer_quote_ready(application_id: int) -> bool:
    """Send customer notifications after admin sets a passport renewal quote."""
    application = (
        Application.objects.select_related("user", "service")
        .filter(id=application_id)
        .first()
    )
    if not application:
        return False

    recipient = (getattr(application.user, "email", "") or "").strip()
    customer_name = (
        f"{getattr(application.user, 'first_name', '')} {getattr(application.user, 'last_name', '')}".strip()
        or "Customer"
    )
    file_number = (application.file_number or application.reference_number or "").strip()
    from core.email_branding import get_frontend_base_url, render_email_html

    dashboard_base = get_frontend_base_url()
    dashboard_url = f"{dashboard_base}/dashboard/document-audit"
    quote_amount = _quote_amount_major_text(application)
    expires_at = application.quote_expires_at
    expires_at_text = timezone.localtime(expires_at).strftime("%d %b %Y, %H:%M") if expires_at else "N/A"
    valid_days = max(int((application.quote_expires_at - application.quote_set_at).days), 1) if application.quote_expires_at and application.quote_set_at else 7

    if recipient:
        try:
            send_mail(
                subject=f"Your FlyOCI Passport Renewal Quote is Ready - {file_number}",
                message=(
                    f"Dear {customer_name},\n"
                    "Your passport renewal quote is ready.\n\n"
                    f"File Number: {file_number}\n"
                    f"Quote Amount: GBP {quote_amount}\n"
                    f"Valid Until: {expires_at_text}\n\n"
                    "Please log in to your dashboard to review and pay.\n\n"
                    f"Link: {dashboard_url}?reference={file_number}\n\n"
                    f"This quote expires in {valid_days} days."
                ),
                from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
                recipient_list=[recipient],
                fail_silently=not settings.DEBUG,
            )
            ActivityLog.objects.create(
                user=application.user,
                application=application,
                action_type="send_email",
                entity_type="application",
                entity_id=application.id,
                change_description="Quote ready email sent to customer.",
            )
        except Exception:
            logger.exception("Failed sending quote-ready email for application %s", application.id)

    phone = (getattr(application.user, "phone_number", "") or "").strip()
    if phone:
        try:
            # Placeholder integration point for WhatsApp provider.
            logger.info(
                "WhatsApp quote-ready notification queued for %s: Hi %s, your FlyOCI passport renewal quote is ready. Amount: GBP %s. Valid until %s. Check your dashboard to proceed.",
                phone,
                customer_name,
                quote_amount,
                expires_at_text,
            )
            ActivityLog.objects.create(
                user=application.user,
                application=application,
                action_type="send_whatsapp",
                entity_type="application",
                entity_id=application.id,
                change_description="Quote ready WhatsApp notification queued for customer.",
            )
        except Exception:
            logger.exception("Failed sending quote-ready WhatsApp notification for application %s", application.id)

    _append_dashboard_notification(
        application,
        category="quote_ready",
        subject=f"Your passport renewal quote is ready: GBP {quote_amount}",
        description=f"Your passport renewal quote is ready: GBP {quote_amount}",
        priority="HIGH",
    )
    application.save(update_fields=["audit_logs", "updated_at"])
    resolve_passport_followup_alert(application)
    return True


def notify_customer_quote_expired(application_id: int) -> bool:
    """Notify customer and admin when a passport quote expires."""
    application = (
        Application.objects.select_related("user", "service")
        .filter(id=application_id)
        .first()
    )
    if not application:
        return False

    recipient = (getattr(application.user, "email", "") or "").strip()
    customer_name = (
        f"{getattr(application.user, 'first_name', '')} {getattr(application.user, 'last_name', '')}".strip()
        or "Customer"
    )
    file_number = (application.file_number or application.reference_number or "").strip()
    quote_amount = _quote_amount_major_text(application)

    if recipient:
        try:
            send_mail(
                subject=f"Passport renewal quote expired - {file_number}",
                message=(
                    f"Dear {customer_name},\n"
                    "Your passport renewal quote has expired.\n"
                    f"File Number: {file_number}\n"
                    f"Quoted Amount: GBP {quote_amount}\n"
                    "Please contact support to request a fresh quote."
                ),
                from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
                recipient_list=[recipient],
                fail_silently=not settings.DEBUG,
            )
        except Exception:
            logger.exception("Failed sending quote-expired email for application %s", application.id)

    phone = (getattr(application.user, "phone_number", "") or "").strip()
    if phone:
        try:
            logger.info(
                "WhatsApp quote-expired notification queued for %s: Hi %s, your FlyOCI passport renewal quote has expired. Please contact support for a new quote.",
                phone,
                customer_name,
            )
        except Exception:
            logger.exception("Failed sending quote-expired WhatsApp notification for application %s", application.id)

    _append_dashboard_notification(
        application,
        category="quote_expired",
        subject="Your passport renewal quote has expired",
        description="Your passport renewal quote has expired. Please contact us for a new quote.",
        priority="HIGH",
    )
    application.save(update_fields=["audit_logs", "updated_at"])

    _upsert_followup_alert(
        application,
        title="Passport renewal quote expired",
        message=f"Passport renewal quote expired for {file_number}. Admin follow-up required.",
        key_suffix="quote_expired",
    )
    return True


def notify_admin_quote_needed(application: Application) -> None:
    """Create an admin follow-up alert and bell notification when quote is requested."""
    file_number = (application.file_number or application.reference_number or "").strip()
    applicant_name = (
        f"{getattr(application.user, 'first_name', '')} {getattr(application.user, 'last_name', '')}".strip()
        or (getattr(application.user, "email", "") or "Customer")
    )
    _upsert_followup_alert(
        application,
        title="Passport renewal quote required",
        message=(
            f"New passport renewal request received for {file_number}. "
            "Quote required from admin. "
            f"Passport renewal quote needed: {file_number} - {applicant_name}"
        ),
    )


def expire_passport_quotes() -> dict:
    """Mark expired passport quotes and trigger customer/admin notifications."""
    now_ts = timezone.now()
    queryset = Application.objects.select_related("service", "user").filter(
        service__service_type="passport_renewal",
        quote_status="QUOTED",
        quote_expires_at__lt=now_ts,
    )
    processed = 0
    for application in queryset:
        application.quote_status = "EXPIRED"
        application.application_status = "pending_quote"
        application.save(update_fields=["quote_status", "application_status", "updated_at"])
        ActivityLog.objects.create(
            user=application.user,
            application=application,
            action_type="update",
            entity_type="application",
            entity_id=application.id,
            change_description="Passport renewal quote expired automatically.",
        )
        notify_customer_quote_expired(application.id)
        processed += 1

    return {"expired_quotes": processed}
