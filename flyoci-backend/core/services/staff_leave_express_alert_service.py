"""Alert admin when staff on leave still hold open express tickets."""

from __future__ import annotations

import logging
from datetime import date
from html import escape

from django.conf import settings
from django.core.mail import send_mail
from django.db.models import Q
from django.utils import timezone

from core.email_branding import render_email_html
from core.models import AdminAlert, StaffLeave, StaffUser, Task
from core.services.task_routing_service import application_is_express

logger = logging.getLogger(__name__)

STAFF_LEAVE_EXPRESS_ALERT_TYPE = "staff_leave_express"
OPEN_TASK_STATUSES = ("new", "in_progress", "blocked")
# Leave types that mean the person should not keep express work unattended.
BLOCKING_LEAVE_TYPES = ("full_day", "half_day", "sick", "other")


def _express_fee_plan_q() -> Q:
    return (
        Q(application__fee_plan_code__iexact="express")
        | Q(application__fee_plan_code__istartswith="express")
        | Q(application__fee_plan_code__iendswith="__express")
        | Q(application__fee_plan_code__iexact="urgent")
        | Q(application__fee_plan_code__istartswith="urgent")
    )


def list_open_express_tickets_for_staff(staff_user: StaffUser) -> list[Task]:
    """Open tasks on express/urgent cases currently assigned to this staff member."""
    if not staff_user or not getattr(staff_user, "id", None):
        return []
    qs = (
        Task.objects.filter(
            assigned_staff_id=staff_user.id,
            status__in=OPEN_TASK_STATUSES,
        )
        .filter(_express_fee_plan_q())
        .select_related("application", "application__service")
        .order_by("deadline", "id")
    )
    # Defense in depth: keep only rows that still look express.
    return [task for task in qs if application_is_express(task.application)]


def _admin_emails() -> list[str]:
    return list(
        StaffUser.objects.filter(role="admin", is_active=True)
        .exclude(email__isnull=True)
        .exclude(email__exact="")
        .values_list("email", flat=True)
    )


def _ticket_summaries(tasks: list[Task]) -> list[dict]:
    rows: list[dict] = []
    for task in tasks:
        app = task.application
        ref = (getattr(app, "reference_number", None) or getattr(app, "file_number", None) or str(app.id)).strip()
        rows.append(
            {
                "task_id": task.id,
                "task_type": task.task_type,
                "priority": task.priority,
                "status": task.status,
                "reference_number": ref,
                "fee_plan_code": getattr(app, "fee_plan_code", "") or "",
                "application_id": app.id,
            }
        )
    return rows


def _upsert_leave_express_alert(
    *,
    staff_user: StaffUser,
    leave: StaffLeave,
    tasks: list[Task],
) -> AdminAlert:
    leave_date = leave.date.isoformat() if leave.date else timezone.localdate().isoformat()
    key = f"staff-leave-express:{staff_user.id}:{leave_date}"
    summaries = _ticket_summaries(tasks)
    refs = [row["reference_number"] for row in summaries if row.get("reference_number")]
    ref_preview = ", ".join(refs[:8]) + ("…" if len(refs) > 8 else "")
    title = "Express tickets on staff leave"
    message = (
        f"{staff_user.full_name} is on {leave.leave_type.replace('_', ' ')} leave "
        f"({leave_date}) but still has {len(tasks)} open express ticket(s)"
        + (f": {ref_preview}." if ref_preview else ".")
        + " Reassign these urgent cases so they are not blocked."
    )
    metadata = {
        "staff_id": staff_user.id,
        "staff_name": staff_user.full_name,
        "leave_id": leave.id,
        "leave_date": leave_date,
        "leave_type": leave.leave_type,
        "express_ticket_count": len(tasks),
        "express_tickets": summaries,
        "notify_roles": ["admin"],
    }
    now = timezone.now()
    alert, created = AdminAlert.objects.get_or_create(
        key=key,
        defaults={
            "alert_type": STAFF_LEAVE_EXPRESS_ALERT_TYPE,
            "severity": "critical",
            "status": "open",
            "title": title,
            "message": message,
            "source_reference": f"staff_id:{staff_user.id}",
            "metadata": metadata,
            "occurrences": 1,
            "first_seen_at": now,
            "last_seen_at": now,
        },
    )
    if not created:
        alert.alert_type = STAFF_LEAVE_EXPRESS_ALERT_TYPE
        alert.severity = "critical"
        alert.status = "open"
        alert.title = title
        alert.message = message
        alert.metadata = metadata
        alert.last_seen_at = now
        alert.resolved_at = None
        alert.occurrences = (alert.occurrences or 0) + 1
        alert.save(
            update_fields=[
                "alert_type",
                "severity",
                "status",
                "title",
                "message",
                "metadata",
                "last_seen_at",
                "resolved_at",
                "occurrences",
                "updated_at",
            ]
        )
    return alert


def _send_admin_leave_express_email(
    *,
    staff_user: StaffUser,
    leave: StaffLeave,
    tasks: list[Task],
) -> bool:
    recipients = _admin_emails()
    if not recipients:
        fallback = (getattr(settings, "DEFAULT_OPS_EMAIL", "") or "").strip()
        if fallback:
            recipients = [fallback]
    if not recipients:
        logger.warning("No admin email for leave+express alert (staff_id=%s)", staff_user.id)
        return False

    leave_date = leave.date.isoformat() if leave.date else timezone.localdate().isoformat()
    lines = []
    for row in _ticket_summaries(tasks)[:20]:
        lines.append(
            f"- {row['reference_number']} ({row['task_type']}, {row['status']}, plan={row['fee_plan_code']})"
        )
    body_text = (
        f"{staff_user.full_name} ({staff_user.role}) is on leave "
        f"({leave.leave_type.replace('_', ' ')} — {leave_date}) "
        f"but still has {len(tasks)} open express ticket(s).\n\n"
        + "\n".join(lines)
        + "\n\nPlease reassign these urgent cases in the admin console."
    )
    subject = f"FlyOCI — Express tickets while {staff_user.full_name} is on leave"
    try:
        send_mail(
            subject=subject,
            message=body_text,
            from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
            recipient_list=recipients,
            html_message=render_email_html(
                subject,
                f"<p>{escape(body_text).replace(chr(10), '<br/>')}</p>",
                footer_tagline="Staff Leave · Express Workload",
            ),
            fail_silently=not getattr(settings, "DEBUG", False),
        )
        return True
    except Exception:
        logger.exception("Failed to email admin about leave+express tickets (staff_id=%s)", staff_user.id)
        return False


def notify_admin_if_leave_has_express_tickets(
    *,
    staff_user: StaffUser,
    leave: StaffLeave,
    send_email: bool = True,
) -> dict | None:
    """
    If this leave day is today and the staff still holds open express tickets,
    upsert an admin alert and email admin. Returns a summary dict, or None if no action.
    """
    if not staff_user or not leave:
        return None
    if (getattr(staff_user, "role", "") or "").strip().lower() == "admin":
        return None
    if leave.leave_type not in BLOCKING_LEAVE_TYPES:
        return None
    if leave.date != timezone.localdate():
        # Future / past leave days are handled by the daily scan when the date becomes today.
        return None

    tasks = list_open_express_tickets_for_staff(staff_user)
    if not tasks:
        return None

    alert = _upsert_leave_express_alert(staff_user=staff_user, leave=leave, tasks=tasks)
    emailed = False
    if send_email:
        emailed = _send_admin_leave_express_email(staff_user=staff_user, leave=leave, tasks=tasks)

    return {
        "staff_id": staff_user.id,
        "leave_id": leave.id,
        "leave_date": leave.date.isoformat(),
        "express_ticket_count": len(tasks),
        "alert_id": alert.id,
        "emailed": emailed,
    }


def scan_staff_on_leave_with_express_tickets(*, on_date: date | None = None) -> list[dict]:
    """Scan today's leave entries and notify admin for any with open express tickets."""
    day = on_date or timezone.localdate()
    results: list[dict] = []
    rows = (
        StaffLeave.objects.filter(date=day, leave_type__in=BLOCKING_LEAVE_TYPES)
        .exclude(staff__role="admin")
        .select_related("staff")
    )
    for leave in rows:
        staff = leave.staff
        if not staff or not staff.is_active:
            continue
        try:
            outcome = notify_admin_if_leave_has_express_tickets(
                staff_user=staff,
                leave=leave,
                send_email=True,
            )
            if outcome:
                results.append(outcome)
        except Exception:
            logger.exception(
                "Failed leave+express scan for staff_id=%s leave_id=%s",
                getattr(staff, "id", None),
                leave.id,
            )
    return results
