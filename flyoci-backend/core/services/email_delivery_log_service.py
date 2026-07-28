"""Track outbound emails (staff + customer) for the admin Logs module."""
from __future__ import annotations

import logging
from typing import Iterable

from django.conf import settings
from django.core.mail import send_mail

from core.models import EmailDeliveryLog, StaffUser, User

logger = logging.getLogger(__name__)


def _normalize_recipients(recipient_list: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    normalized: list[str] = []
    for raw in recipient_list:
        email = str(raw or "").strip().lower()
        if not email or email in seen:
            continue
        seen.add(email)
        normalized.append(email)
    return normalized


def _infer_recipient_type(email: str) -> str:
    lowered = email.strip().lower()
    if StaffUser.objects.filter(email__iexact=lowered, is_active=True).exists():
        return "staff"
    if User.objects.filter(email__iexact=lowered).exists():
        return "user"
    return "other"


def _write_delivery_log(
    *,
    recipient_email: str,
    recipient_type: str,
    subject: str,
    status: str,
    error_message: str = "",
    context_label: str = "",
    application_reference: str = "",
    triggered_by: str = "system",
) -> None:
    try:
        EmailDeliveryLog.objects.create(
            recipient_email=recipient_email,
            recipient_type=recipient_type or "other",
            subject=(subject or "FlyOCI notification")[:255],
            status=status,
            error_message=(error_message or "")[:2000],
            context_label=(context_label or "")[:120],
            application_reference=(application_reference or "")[:64],
            triggered_by=(triggered_by or "system")[:100],
        )
    except Exception:
        logger.exception("Failed to persist email delivery log for %s", recipient_email)


def send_tracked_email(
    *,
    subject: str,
    message: str,
    recipient_list: Iterable[str],
    from_email: str | None = None,
    html_message: str | None = None,
    fail_silently: bool | None = None,
    recipient_type: str | None = None,
    context_label: str = "",
    application_reference: str = "",
    triggered_by: str = "system",
) -> int:
    """
    Send email via Django mail backend and log one row per recipient.
    Returns number of successfully delivered messages (Django send_mail semantics).
    """
    recipients = _normalize_recipients(recipient_list)
    if not recipients:
        return 0

    resolved_fail_silently = settings.DEBUG if fail_silently is None else fail_silently
    try:
        from core.mail_credentials import resolve_default_from_email

        resolved_from = from_email or resolve_default_from_email() or getattr(settings, "DEFAULT_FROM_EMAIL", None)
    except Exception:
        resolved_from = from_email or getattr(settings, "DEFAULT_FROM_EMAIL", None)
    delivered_total = 0

    for recipient in recipients:
        resolved_type = recipient_type or _infer_recipient_type(recipient)
        try:
            count = send_mail(
                subject=subject,
                message=message,
                from_email=resolved_from,
                recipient_list=[recipient],
                html_message=html_message,
                fail_silently=resolved_fail_silently,
            )
            if count:
                delivered_total += count
                _write_delivery_log(
                    recipient_email=recipient,
                    recipient_type=resolved_type,
                    subject=subject,
                    status="sent",
                    context_label=context_label,
                    application_reference=application_reference,
                    triggered_by=triggered_by,
                )
            else:
                _write_delivery_log(
                    recipient_email=recipient,
                    recipient_type=resolved_type,
                    subject=subject,
                    status="failed",
                    error_message="SMTP backend returned 0 (not delivered).",
                    context_label=context_label,
                    application_reference=application_reference,
                    triggered_by=triggered_by,
                )
        except Exception as exc:
            _write_delivery_log(
                recipient_email=recipient,
                recipient_type=resolved_type,
                subject=subject,
                status="failed",
                error_message=str(exc),
                context_label=context_label,
                application_reference=application_reference,
                triggered_by=triggered_by,
            )
            logger.warning("Failed to send email to %s (%s): %s", recipient, context_label or subject, exc)
            if not resolved_fail_silently:
                raise

    return delivered_total
