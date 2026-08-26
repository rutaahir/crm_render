"""Security helpers for staff lockout, idle logout, and permission checks."""

from __future__ import annotations

import logging
from datetime import timedelta

from django.core.cache import cache
from django.core.mail import send_mail
from django.db.models import Q
from django.utils import timezone
from django.conf import settings

from core.models import AdminAlert, StaffAuditLog, StaffUser

logger = logging.getLogger(__name__)
STAFF_IDLE_CACHE_PREFIX = "flyoci:staff:auto_logout:"
STAFF_IDLE_ALERT_PREFIX = "staff-idle:"
STAFF_LOCKOUT_THRESHOLD = 3
STAFF_IDLE_MINUTES = 30


def get_staff_last_activity(staff_user: StaffUser) -> timezone.datetime | None:
    """Return the latest known staff activity timestamp."""
    if getattr(staff_user, "last_activity", None):
        return staff_user.last_activity
    latest_audit = StaffAuditLog.objects.filter(staff_user=staff_user).order_by("-timestamp").only("timestamp").first()
    if latest_audit:
        return latest_audit.timestamp
    return staff_user.last_login


def record_staff_activity(staff_user: StaffUser) -> None:
    """Update the cached staff activity timestamp."""
    staff_user.last_activity = timezone.now()
    staff_user.save(update_fields=["last_activity"])


def clear_staff_auto_logout(staff_user: StaffUser) -> None:
    """Remove the auto-logout marker for a staff user."""
    cache.delete(f"{STAFF_IDLE_CACHE_PREFIX}{staff_user.id}")


def mark_staff_auto_logout(staff_user: StaffUser) -> None:
    """Mark a staff account as auto-logged-out because of inactivity (session gate only)."""
    # Keep marker long enough that a later request still hits the idle gate until re-login.
    cache.set(f"{STAFF_IDLE_CACHE_PREFIX}{staff_user.id}", True, timeout=24 * 60 * 60)


def is_staff_auto_logged_out(staff_user: StaffUser) -> bool:
    """Check whether a staff user is currently marked as auto-logged-out."""
    return bool(cache.get(f"{STAFF_IDLE_CACHE_PREFIX}{staff_user.id}"))


def is_staff_idle_expired(staff_user: StaffUser) -> bool:
    """
    Return True when a console account (admin or staff) has been idle for STAFF_IDLE_MINUTES+.

    Missing activity timestamps do not force logout (login / first request will stamp
    activity). Session-only — never deletes data.
    """
    last_activity = get_staff_last_activity(staff_user)
    if not last_activity:
        return False
    return timezone.now() - last_activity >= timedelta(minutes=STAFF_IDLE_MINUTES)


def enforce_staff_idle_logout(staff_user: StaffUser) -> bool:
    """
    If a console account is idle past the limit, mark auto-logout and return True.

    Applies to admin and staff. Only clears the session gate (cache flag + audit log).
    Does not deactivate the account or delete any application/case data.
    """
    if is_staff_auto_logged_out(staff_user) or is_staff_idle_expired(staff_user):
        already_marked = is_staff_auto_logged_out(staff_user)
        mark_staff_auto_logout(staff_user)
        if not already_marked:
            idle_minutes = calculate_idle_minutes(staff_user)
            StaffAuditLog.objects.create(
                staff_user=staff_user,
                action="AUTO_LOGOUT",
                target=f"idle_minutes:{idle_minutes}",
            )
            try:
                upsert_staff_idle_alert(staff_user, idle_minutes)
            except Exception:
                logger.exception("Failed to upsert idle alert for staff %s", staff_user.id)
        return True
    return False


def _send_admin_lockout_email(staff_user: StaffUser, ip_address: str | None) -> None:
    """Email all active admins about a lockout event."""
    recipients = list(
        StaffUser.objects.filter(role="admin", is_active=True)
        .exclude(email__isnull=True)
        .exclude(email__exact="")
        .values_list("email", flat=True)
    )
    if not recipients:
        return

    message = f"{staff_user.full_name} locked after 3 failed attempts from IP: {ip_address or 'unknown'}"
    from core.email_branding import render_email_html

    send_mail(
        subject="FlyOCI security breach alert",
        message=message,
        from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
        recipient_list=recipients,
        html_message=render_email_html(
            "FlyOCI security breach alert",
            f"<p>{message}</p>",
            footer_tagline="Security Alert",
        ),
        fail_silently=False,
    )


def create_security_breach_alert(staff_user: StaffUser, ip_address: str | None) -> AdminAlert:
    """Create or update the security breach admin alert for a locked account."""
    key = f"security-breach:{staff_user.id}"
    alert, created = AdminAlert.objects.get_or_create(
        key=key,
        defaults={
            "alert_type": "security_breach",
            "severity": "critical",
            "status": "open",
            "title": "Security breach",
            "message": f"{staff_user.full_name} locked after 3 failed attempts from IP: {ip_address or 'unknown'}",
            "source_reference": f"staff_id:{staff_user.id}",
            "metadata": {"staff_id": staff_user.id, "ip_address": ip_address},
            "occurrences": 1,
            "first_seen_at": timezone.now(),
            "last_seen_at": timezone.now(),
        },
    )
    if not created:
        alert.message = f"{staff_user.full_name} locked after 3 failed attempts from IP: {ip_address or 'unknown'}"
        alert.metadata = {"staff_id": staff_user.id, "ip_address": ip_address}
        alert.severity = "critical"
        alert.status = "open"
        alert.last_seen_at = timezone.now()
        alert.occurrences = (alert.occurrences or 0) + 1
        alert.save(update_fields=["message", "metadata", "severity", "status", "last_seen_at", "occurrences", "updated_at"])
    return alert


def register_failed_staff_login(staff_user: StaffUser, ip_address: str | None) -> bool:
    """Increment failed staff login attempts and lock the account when needed."""
    staff_user.failed_login_attempts = (staff_user.failed_login_attempts or 0) + 1
    updates = ["failed_login_attempts"]
    locked = False
    if staff_user.role == "admin":
        staff_user.save(update_fields=updates)
        return False
    if staff_user.failed_login_attempts >= STAFF_LOCKOUT_THRESHOLD:
        staff_user.is_locked = True
        staff_user.locked_at = timezone.now()
        updates.extend(["is_locked", "locked_at"])
        locked = True
    staff_user.save(update_fields=updates)

    if locked:
        create_security_breach_alert(staff_user, ip_address)
        _send_admin_lockout_email(staff_user, ip_address)
    return locked


def reset_failed_staff_logins(staff_user: StaffUser) -> None:
    """Clear failed login counters for a staff user after successful authentication."""
    staff_user.failed_login_attempts = 0
    staff_user.save(update_fields=["failed_login_attempts"])


def unlock_staff_account(*, staff_user: StaffUser, unlocked_by: StaffUser, ip_address: str | None = None) -> None:
    """Unlock a staff account and notify the user."""
    staff_user.is_locked = False
    staff_user.locked_at = None
    staff_user.failed_login_attempts = 0
    staff_user.save(update_fields=["is_locked", "locked_at", "failed_login_attempts"])
    StaffAuditLog.objects.create(
        staff_user=unlocked_by,
        action="unlock_staff_account",
        target=f"staff_id:{staff_user.id}|username:{staff_user.username}",
        ip_address=ip_address,
    )
    if staff_user.email:
        from core.email_branding import render_email_html

        send_mail(
            subject="FlyOCI account unlocked",
            message="Your FlyOCI staff account has been unlocked.",
            from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
            recipient_list=[staff_user.email],
            html_message=render_email_html(
                "FlyOCI account unlocked",
                "<p>Your FlyOCI staff account has been unlocked. You can sign in again.</p>",
                footer_tagline="Staff Security",
            ),
            fail_silently=False,
        )


def get_staff_idle_priority(idle_minutes: int) -> str:
    """Return the alert priority for a given idle duration."""
    return "high" if idle_minutes >= 60 else "medium"


def upsert_staff_idle_alert(staff_user: StaffUser, idle_minutes: int) -> AdminAlert:
    """Create or refresh a staff idle alert for admins and ops managers."""
    key = f"{STAFF_IDLE_ALERT_PREFIX}{staff_user.id}"
    priority = get_staff_idle_priority(idle_minutes)
    staff_name = (staff_user.full_name or staff_user.username or staff_user.email or f"Staff #{staff_user.id}").strip()
    staff_role = str(getattr(staff_user, "role", "") or "")
    message = f"{staff_name} has been idle for {idle_minutes} minutes."
    metadata = {
        "staff_id": staff_user.id,
        "staff_name": staff_name,
        "staff_role": staff_role,
        "idle_minutes": idle_minutes,
    }
    alert, created = AdminAlert.objects.get_or_create(
        key=key,
        defaults={
            "alert_type": "staff_idle",
            "severity": priority,
            "status": "open",
            "title": f"Staff idle: {staff_name}",
            "message": message,
            "source_reference": f"staff:{staff_name}",
            "metadata": metadata,
            "occurrences": 1,
            "first_seen_at": timezone.now(),
            "last_seen_at": timezone.now(),
        },
    )
    if not created:
        alert.severity = priority
        alert.title = f"Staff idle: {staff_name}"
        alert.message = message
        alert.source_reference = f"staff:{staff_name}"
        alert.metadata = metadata
        alert.status = "open"
        alert.last_seen_at = timezone.now()
        alert.occurrences = (alert.occurrences or 0) + 1
        alert.save(
            update_fields=[
                "severity",
                "title",
                "message",
                "source_reference",
                "metadata",
                "status",
                "last_seen_at",
                "occurrences",
                "updated_at",
            ]
        )
    return alert


def resolve_staff_idle_alert(staff_user: StaffUser) -> None:
    """Resolve a staff idle alert when the account becomes active again."""
    AdminAlert.objects.filter(key=f"{STAFF_IDLE_ALERT_PREFIX}{staff_user.id}").update(status="resolved", resolved_at=timezone.now(), last_seen_at=timezone.now())


def list_staff_to_check_for_idle() -> list[StaffUser]:
    """Return active console users (admin and staff) that should be monitored for idleness."""
    return list(StaffUser.objects.filter(is_active=True))


def calculate_idle_minutes(staff_user: StaffUser) -> int:
    """Calculate a staff user's idle time in minutes."""
    last_activity = get_staff_last_activity(staff_user)
    if not last_activity:
        return 0
    delta = timezone.now() - last_activity
    return max(int(delta.total_seconds() // 60), 0)


def scan_idle_staff() -> list[dict[str, object]]:
    """
    Scan admin and staff and mark idle sessions for auto-logout.

    Session-only: sets a cache gate + idle alert. Does not delete cases,
    documents, tasks, or deactivate the staff account.
    """
    results: list[dict[str, object]] = []
    for staff_user in list_staff_to_check_for_idle():
        try:
            idle_minutes = calculate_idle_minutes(staff_user)
            if idle_minutes >= STAFF_IDLE_MINUTES:
                if enforce_staff_idle_logout(staff_user):
                    results.append(
                        {
                            "staff_id": staff_user.id,
                            "idle_minutes": idle_minutes,
                            "status": "logged_out",
                        }
                    )
            else:
                resolve_staff_idle_alert(staff_user)
                clear_staff_auto_logout(staff_user)
        except Exception:
            logger.exception("Failed to process idle staff: %s", getattr(staff_user, "id", None))
    return results
