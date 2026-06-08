"""IP threshold monitoring, admin alerts, email, and block list."""
from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime, time

from django.conf import settings
from django.core.mail import send_mail
from django.db.models import Q
from django.utils import timezone

from core.models import (
    ActivityLog,
    AdminAlert,
    BlockedIpAddress,
    IpSecuritySettings,
    StaffAuditLog,
    StaffLoginAttempt,
    StaffUser,
)

logger = logging.getLogger(__name__)

TRUSTED_IPS = {"127.0.0.1", "::1", "localhost"}


def get_ip_security_settings() -> IpSecuritySettings:
    settings_row, _ = IpSecuritySettings.objects.get_or_create(
        pk=1,
        defaults={"daily_request_threshold": 25, "alerts_enabled": True},
    )
    return settings_row


def _day_window_start():
    today = timezone.localdate()
    return timezone.make_aware(datetime.combine(today, time.min))


def count_ip_requests_today(ip_address: str | None) -> int:
    ip = str(ip_address or "").strip()
    if not ip or ip in TRUSTED_IPS:
        return 0
    window_start = _day_window_start()
    login_count = StaffLoginAttempt.objects.filter(ip_address=ip, timestamp__gte=window_start).count()
    audit_count = StaffAuditLog.objects.filter(ip_address=ip, timestamp__gte=window_start).count()
    activity_count = ActivityLog.objects.filter(ip_address=ip, created_at__gte=window_start).count()
    return login_count + audit_count + activity_count


def is_ip_blocked(ip_address: str | None) -> bool:
    ip = str(ip_address or "").strip()
    if not ip or ip in TRUSTED_IPS:
        return False
    return BlockedIpAddress.objects.filter(ip_address=ip, is_active=True).exists()


def _admin_recipient_emails() -> list[str]:
    emails = list(
        StaffUser.objects.filter(is_active=True, role__in=["admin", "ops_manager"])
        .exclude(email="")
        .values_list("email", flat=True)
        .distinct()
    )
    fallback = (getattr(settings, "DEFAULT_OPS_EMAIL", "") or "").strip()
    if fallback and fallback not in emails:
        emails.append(fallback)
    return [e for e in emails if e]


def _send_threshold_email(ip: str, count: int, threshold: int) -> None:
    recipients = _admin_recipient_emails()
    if not recipients:
        return
    subject = f"FlyOCI Security — IP threshold exceeded ({ip})"
    message = (
        f"IP address {ip} generated {count} requests today "
        f"(threshold: {threshold} per day).\n\n"
        "Review the Logs module in the admin console and block the IP if needed."
    )
    try:
        from core.email_branding import render_email_html

        send_mail(
            subject=subject,
            message=message,
            from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
            recipient_list=recipients,
            html_message=render_email_html(
                subject,
                f"<p>{message.replace(chr(10), '</p><p>')}</p>",
                footer_tagline="Security Alert",
            ),
            fail_silently=not settings.DEBUG,
        )
    except Exception as exc:
        logger.warning("IP threshold email failed: %s", exc)


def _upsert_ip_threshold_alert(ip: str, count: int, threshold: int) -> AdminAlert:
    today = timezone.localdate().isoformat()
    key = f"ip-threshold:{ip}:{today}"
    now_ts = timezone.now()
    title = f"IP rate limit exceeded — {ip}"
    message = (
        f"{ip} reached {count} requests today (threshold {threshold}/day). "
        "Consider blocking this IP from the Logs module."
    )
    alert, created = AdminAlert.objects.get_or_create(
        key=key,
        defaults={
            "alert_type": "security_breach",
            "severity": "high",
            "status": "open",
            "title": title,
            "message": message,
            "source_reference": ip,
            "metadata": {
                "ip_address": ip,
                "request_count": count,
                "threshold": threshold,
                "notify_roles": ["admin", "ops_manager"],
            },
            "occurrences": 1,
            "first_seen_at": now_ts,
            "last_seen_at": now_ts,
        },
    )
    if not created:
        alert.title = title
        alert.message = message
        alert.severity = "high"
        alert.alert_type = "security_breach"
        alert.source_reference = ip
        alert.metadata = {
            "ip_address": ip,
            "request_count": count,
            "threshold": threshold,
            "notify_roles": ["admin", "ops_manager"],
        }
        alert.last_seen_at = now_ts
        alert.occurrences = (alert.occurrences or 0) + 1
        if alert.status == "resolved":
            alert.status = "open"
        alert.save()
    return alert


def evaluate_ip_after_request(ip_address: str | None) -> dict:
    """After a logged request, check threshold and notify admins once per IP per day."""
    ip = str(ip_address or "").strip()
    if not ip or ip in TRUSTED_IPS:
        return {"evaluated": False}

    config = get_ip_security_settings()
    count = count_ip_requests_today(ip)
    over = count > config.daily_request_threshold

    if over and config.alerts_enabled:
        today = timezone.localdate().isoformat()
        alert_key = f"ip-threshold:{ip}:{today}"
        already_alerted = AdminAlert.objects.filter(key=alert_key).exists()
        if not already_alerted:
            _upsert_ip_threshold_alert(ip, count, config.daily_request_threshold)
            _send_threshold_email(ip, count, config.daily_request_threshold)

    return {
        "evaluated": True,
        "ip_address": ip,
        "count_today": count,
        "threshold": config.daily_request_threshold,
        "over_threshold": over,
        "is_blocked": is_ip_blocked(ip),
    }


def block_ip_address(
    *,
    ip_address: str,
    reason: str = "",
    blocked_by: StaffUser | None = None,
) -> BlockedIpAddress:
    ip = str(ip_address or "").strip()
    row, _ = BlockedIpAddress.objects.update_or_create(
        ip_address=ip,
        defaults={
            "reason": reason,
            "is_active": True,
            "blocked_by_staff_id": blocked_by.id if blocked_by else None,
            "blocked_by_name": blocked_by.full_name if blocked_by else "",
            "blocked_at": timezone.now(),
            "unblocked_at": None,
        },
    )
    return row


def unblock_ip_address(*, ip_address: str) -> bool:
    ip = str(ip_address or "").strip()
    updated = BlockedIpAddress.objects.filter(ip_address=ip, is_active=True).update(
        is_active=False,
        unblocked_at=timezone.now(),
    )
    return updated > 0


def list_ip_counts_today(*, limit: int = 50) -> list[dict]:
    window_start = _day_window_start()
    counter: Counter[str] = Counter()

    for ip in StaffLoginAttempt.objects.filter(timestamp__gte=window_start).exclude(
        Q(ip_address="") | Q(ip_address__isnull=True)
    ).values_list("ip_address", flat=True):
        counter[str(ip)] += 1

    for ip in StaffAuditLog.objects.filter(timestamp__gte=window_start).exclude(
        Q(ip_address="") | Q(ip_address__isnull=True)
    ).values_list("ip_address", flat=True):
        counter[str(ip)] += 1

    for ip in ActivityLog.objects.filter(created_at__gte=window_start).exclude(
        Q(ip_address="") | Q(ip_address__isnull=True)
    ).values_list("ip_address", flat=True):
        counter[str(ip)] += 1

    threshold = get_ip_security_settings().daily_request_threshold
    rows = []
    for ip, count in counter.most_common(limit):
        rows.append(
            {
                "ip_address": ip,
                "count_today": count,
                "over_threshold": count > threshold,
                "is_blocked": is_ip_blocked(ip),
            }
        )
    return rows


def serialize_ip_security_payload() -> dict:
    config = get_ip_security_settings()
    blocked = BlockedIpAddress.objects.filter(is_active=True).order_by("-blocked_at")[:200]
    return {
        "daily_request_threshold": config.daily_request_threshold,
        "alerts_enabled": config.alerts_enabled,
        "blocked_ips": [
            {
                "id": row.id,
                "ip_address": row.ip_address,
                "reason": row.reason,
                "blocked_at": row.blocked_at.isoformat() if row.blocked_at else None,
                "blocked_by": row.blocked_by_name or None,
            }
            for row in blocked
        ],
        "ip_counts_today": list_ip_counts_today(),
    }
