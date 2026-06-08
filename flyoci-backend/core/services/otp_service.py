"""OTP helpers for staff authentication and sensitive actions."""

from __future__ import annotations

import secrets
import logging
from datetime import timedelta

from django.core.cache import cache
from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

from core.models import StaffLoginOTP, StaffUser

logger = logging.getLogger(__name__)

STAFF_OTP_LOGIN_EXPIRY_MINUTES = 10
STAFF_OTP_SENSITIVE_EXPIRY_MINUTES = 5
SENSITIVE_ACTION_CONFIRMATION_PREFIX = "flyoci:sensitive-action-confirmation:"


def generate_6_digit_otp() -> str:
    """Generate a zero-padded 6 digit numeric OTP."""
    return f"{secrets.randbelow(1_000_000):06d}"


def _resolve_expiry_minutes(action_type: str) -> int:
    """Resolve OTP expiry minutes for the requested action type."""
    if action_type == "SENSITIVE_ACTION":
        return STAFF_OTP_SENSITIVE_EXPIRY_MINUTES
    return STAFF_OTP_LOGIN_EXPIRY_MINUTES


def create_staff_otp(*, staff_user: StaffUser, action_type: str) -> StaffLoginOTP:
    """Create and email an OTP for a staff login or sensitive action."""
    otp_code = generate_6_digit_otp()
    expires_at = timezone.now() + timedelta(minutes=_resolve_expiry_minutes(action_type))
    otp = StaffLoginOTP.objects.create(
        staff_user=staff_user,
        otp_code=otp_code,
        expires_at=expires_at,
        is_used=False,
        action_type=action_type,
    )

    recipient = (staff_user.email or "").strip()
    if recipient:
        subject = "FlyOCI verification OTP"
        if action_type == "LOGIN":
            subject = "FlyOCI staff login OTP"
        elif action_type == "SENSITIVE_ACTION":
            subject = "FlyOCI action confirmation OTP"

        message = (
            f"Your FlyOCI OTP is {otp_code}. It expires in {_resolve_expiry_minutes(action_type)} minutes."
        )
        from core.email_branding import render_email_html

        html_message = render_email_html(
            subject,
            f"<p>Your one-time verification code is:</p><p style=\"font-size:28px;font-weight:800;letter-spacing:4px;color:#041020;\">{otp_code}</p><p>This code expires in {_resolve_expiry_minutes(action_type)} minutes.</p>",
            footer_tagline="Staff Security",
        )
        send_mail(
            subject=subject,
            message=message,
            from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
            recipient_list=[recipient],
            html_message=html_message,
            fail_silently=False,
        )

    return otp


def verify_staff_otp(*, staff_user: StaffUser, otp_code: str, action_type: str) -> StaffLoginOTP | None:
    """Validate an unused OTP for the given staff user and action type."""
    otp = (
        StaffLoginOTP.objects.filter(staff_user=staff_user, action_type=action_type, otp_code=str(otp_code).strip(), is_used=False)
        .order_by("-created_at")
        .first()
    )
    if not otp:
        return None
    if otp.is_expired:
        return otp
    otp.is_used = True
    otp.save(update_fields=["is_used"])
    return otp


def has_valid_pending_otp(*, staff_user: StaffUser, action_type: str) -> bool:
    """Check whether a non-expired OTP exists for the requested staff action."""
    otp = StaffLoginOTP.objects.filter(staff_user=staff_user, action_type=action_type, is_used=False).order_by("-created_at").first()
    return bool(otp and not otp.is_expired)


def mark_sensitive_action_confirmed(*, staff_user: StaffUser, action_type: str = "SENSITIVE_ACTION") -> None:
    """Mark a sensitive action as confirmed for the current staff user."""
    cache.set(f"{SENSITIVE_ACTION_CONFIRMATION_PREFIX}{staff_user.id}:{action_type}", True, timeout=STAFF_OTP_SENSITIVE_EXPIRY_MINUTES * 60)


def has_sensitive_action_confirmation(*, staff_user: StaffUser, action_type: str = "SENSITIVE_ACTION") -> bool:
    """Check whether the staff user recently confirmed a sensitive action OTP."""
    return bool(cache.get(f"{SENSITIVE_ACTION_CONFIRMATION_PREFIX}{staff_user.id}:{action_type}"))


def consume_sensitive_action_confirmation(*, staff_user: StaffUser, action_type: str = "SENSITIVE_ACTION") -> None:
    """Consume the sensitive action confirmation so it cannot be reused."""
    cache.delete(f"{SENSITIVE_ACTION_CONFIRMATION_PREFIX}{staff_user.id}:{action_type}")
