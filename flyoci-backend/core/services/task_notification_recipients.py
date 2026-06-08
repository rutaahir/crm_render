"""Resolve email and in-app alert targets for task-related notifications."""
from __future__ import annotations

from django.conf import settings

from core.models import StaffUser, Task

OPEN_TASK_STATUSES = ("new", "in_progress", "blocked")
UNASSIGNED_NOTIFY_ROLES = ("admin", "ops_manager")


def _staff_emails(roles: tuple[str, ...]) -> list[str]:
    return list(
        StaffUser.objects.filter(is_active=True, role__in=roles)
        .exclude(email__isnull=True)
        .exclude(email="")
        .values_list("email", flat=True)
        .distinct()
    )


def _dedupe_emails(emails: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in emails:
        email = (raw or "").strip()
        key = email.lower()
        if email and key not in seen:
            seen.add(key)
            out.append(email)
    return out


def _admin_ops_emails() -> list[str]:
    emails = _staff_emails(UNASSIGNED_NOTIFY_ROLES)
    fallback = (getattr(settings, "DEFAULT_OPS_EMAIL", "") or "").strip()
    if fallback:
        emails.append(fallback)
    return _dedupe_emails(emails)


def admin_ops_notification_targets() -> dict:
    """Admin + ops manager only (unassigned task notifications)."""
    return {
        "emails": _admin_ops_emails(),
        "notify_staff_id": None,
        "notify_roles": list(UNASSIGNED_NOTIFY_ROLES),
    }


def _admin_ops_targets() -> dict:
    return admin_ops_notification_targets()


def _assigned_task_targets(staff: StaffUser) -> dict:
    emails = _admin_ops_emails()
    if staff.is_active and staff.email:
        emails = _dedupe_emails(emails + [staff.email.strip()])
    return {
        "emails": emails,
        "notify_staff_id": staff.id if staff.is_active else None,
        "notify_roles": list(UNASSIGNED_NOTIFY_ROLES),
    }


def resolve_task_related_targets(
    application_id: int,
    *,
    task_types: tuple[str, ...] | None = None,
    prefer_task: Task | None = None,
) -> dict:
    """
    Unassigned task → admin + ops_manager only.
    Assigned task → admin + ops_manager + assignee.
    When prefer_task is supplied, only that task's assignment state is used
    (do not inherit assignees from other open tasks on the same case).
    """
    if prefer_task is not None:
        staff = prefer_task.assigned_staff
        if prefer_task.assigned_staff_id and staff and staff.is_active:
            return _assigned_task_targets(staff)
        return _admin_ops_targets()

    queryset = Task.objects.filter(
        application_id=application_id,
        status__in=OPEN_TASK_STATUSES,
        assigned_staff_id__isnull=False,
        assigned_staff__is_active=True,
    ).select_related("assigned_staff")
    if task_types:
        queryset = queryset.filter(task_type__in=task_types)
    task = queryset.order_by("-updated_at", "-id").first()

    if task and task.assigned_staff:
        return _assigned_task_targets(task.assigned_staff)

    return _admin_ops_targets()


def filter_emails_by_notification_module(emails: list[str], module_key: str) -> list[str]:
    """Keep only staff whose notification preference allows this module."""
    if not emails or not module_key:
        return _dedupe_emails(emails or [])
    from core.admin_console_api import _get_staff_notification_prefs
    from core.admin_console_config import notification_module_enabled

    normalized = [(e or "").strip() for e in emails if (e or "").strip()]
    staff_rows = StaffUser.objects.filter(is_active=True, email__in=normalized)
    staff_by_email = {(s.email or "").strip().lower(): s for s in staff_rows}
    allowed: list[str] = []
    for email in normalized:
        staff = staff_by_email.get(email.lower())
        if not staff:
            allowed.append(email)
            continue
        prefs = _get_staff_notification_prefs(staff)
        if notification_module_enabled(prefs, module_key, staff.role):
            allowed.append(email)
    return _dedupe_emails(allowed)


def apply_targets_to_alert_metadata(metadata: dict, targets: dict) -> dict:
    out = dict(metadata)
    notify_staff_id = targets.get("notify_staff_id")
    notify_roles = targets.get("notify_roles") or []
    if notify_staff_id:
        out["notify_staff_id"] = notify_staff_id
    else:
        out.pop("notify_staff_id", None)
    if notify_roles:
        out["notify_roles"] = list(notify_roles)
    else:
        out.pop("notify_roles", None)
    return out
