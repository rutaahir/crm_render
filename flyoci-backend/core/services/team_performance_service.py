"""Team performance metrics for admin dashboard (period-scoped)."""
from collections import defaultdict
from datetime import datetime, time, timedelta

from django.db.models import Q
from django.utils import timezone

from core.models import AdminAlert, Application, StaffLeave, Task
from core.services.staff_revenue_service import build_application_staff_attribution

PERIOD_ALIASES = {
    "day": "day",
    "daily": "day",
    "today": "day",
    "week": "week",
    "weekly": "week",
    "month": "month",
    "monthly": "month",
    "this_month": "month",
    "last_30": "last_30",
    "last30": "last_30",
    "all": "all",
    "all_time": "all",
}

PERIOD_LABELS = {
    "day": "Today",
    "week": "Last 7 days",
    "month": "This month",
    "last_30": "Last 30 days",
    "all": "All time",
}

PERIOD_WINDOW_DAYS = {
    "day": 1,
    "week": 7,
    "month": None,  # calendar month; length varies
    "last_30": 30,
    "all": None,
}

LEAVE_TYPE_LABELS = {
    "full_day": "Full day",
    "half_day": "Half day",
    "sick": "Sick",
    "other": "Other",
}


def resolve_team_period(raw: str | None) -> tuple[str, timezone.datetime | None, int | None, str]:
    key = PERIOD_ALIASES.get(str(raw or "month").strip().lower(), "month")
    now = timezone.now()
    today = timezone.localdate()
    if key == "day":
        window_start = timezone.make_aware(datetime.combine(today, time.min))
    elif key == "week":
        window_start = now - timedelta(days=7)
    elif key == "month":
        window_start = timezone.make_aware(datetime.combine(today.replace(day=1), time.min))
    elif key == "last_30":
        window_start = now - timedelta(days=30)
    else:
        window_start = None
    return key, window_start, PERIOD_WINDOW_DAYS[key], PERIOD_LABELS[key]


def _cases_completed_by_staff(window_start) -> dict[int, int]:
    attribution = build_application_staff_attribution()
    counts: dict[int, int] = defaultdict(int)
    qs = Application.objects.filter(completion_date__isnull=False).only("id", "completion_date")
    if window_start is not None:
        qs = qs.filter(completion_date__gte=window_start)
    for app_id, _completion_date in qs.values_list("id", "completion_date"):
        staff_id = attribution.get(app_id)
        if staff_id:
            counts[staff_id] += 1
    return counts


def _task_turnaround_minutes(task: Task) -> float | None:
    """Prefer stored time_taken_minutes, else completed_at − created_at, else updated_at − created_at."""
    stored = getattr(task, "time_taken_minutes", None)
    if stored is not None:
        try:
            value = float(stored)
            if value >= 0:
                return value
        except (TypeError, ValueError):
            pass

    created = getattr(task, "created_at", None)
    if not created:
        return None

    end = getattr(task, "completed_at", None) or getattr(task, "updated_at", None)
    if not end:
        return None

    diff_minutes = (end - created).total_seconds() / 60
    if diff_minutes < 0:
        return None
    return diff_minutes


def _peer_reassignment_counts(window_start) -> dict[int, int]:
    """Count peer reassignments made by each staff (assignment_source=peer_reassign)."""
    qs = AdminAlert.objects.filter(
        alert_type="task_assigned",
    ).filter(
        Q(metadata__assignment_source="peer_reassign"),
    )
    if window_start is not None:
        qs = qs.filter(created_at__gte=window_start)

    counts: dict[int, int] = defaultdict(int)
    for metadata in qs.values_list("metadata", flat=True):
        if not isinstance(metadata, dict):
            continue
        raw = metadata.get("assigned_by_id")
        try:
            staff_id = int(raw)
        except (TypeError, ValueError):
            continue
        if staff_id > 0:
            counts[staff_id] += 1
    return counts


def _leave_today_by_staff() -> dict[int, dict]:
    """Map staff_id → today's StaffLeave summary (matches calendar / auto-assign)."""
    today = timezone.localdate()
    out: dict[int, dict] = {}
    for row in StaffLeave.objects.filter(date=today).select_related("staff"):
        if getattr(row.staff, "role", "") == "admin":
            continue
        leave_type = str(row.leave_type or "")
        out[row.staff_id] = {
            "leave_type": leave_type,
            "leave_label": LEAVE_TYPE_LABELS.get(leave_type, leave_type.replace("_", " ").title()),
            "blocks_auto_assign": leave_type in {"full_day", "sick"},
            "reason": row.reason or "",
        }
    return out


def build_staff_team_performance(
    staff_rows,
    *,
    window_start,
    revenue_by_id: dict[int, dict],
) -> list[dict]:
    now_ts = timezone.now()
    cases_completed_map = _cases_completed_by_staff(window_start)
    reassign_map = _peer_reassignment_counts(window_start)
    leave_today_map = _leave_today_by_staff()

    rows: list[dict] = []
    for staff in staff_rows:
        # Keep Team Performance aligned with calendar: never include System Admin.
        if getattr(staff, "role", "") == "admin":
            continue

        period_tasks = Task.objects.filter(assigned_staff=staff)
        if window_start is not None:
            period_tasks = period_tasks.filter(created_at__gte=window_start)

        # Active workload only — cancelled tasks are excluded so
        # assigned = completed + pending and accuracy stays precise.
        active_tasks = period_tasks.exclude(status="cancelled")
        assigned = active_tasks.count()
        completed_qs = active_tasks.filter(status="completed")
        completed = completed_qs.count()
        pending = active_tasks.filter(status__in=["new", "in_progress", "blocked"]).count()
        cases_generated = active_tasks.values("application_id").distinct().count()

        sla_breach = active_tasks.filter(
            deadline__isnull=False,
            deadline__lt=now_ts,
        ).exclude(status="completed").count()

        completed_tasks = completed_qs.only(
            "created_at", "updated_at", "completed_at", "time_taken_minutes"
        )
        total_minutes = 0.0
        timed_count = 0
        for task in completed_tasks:
            diff_minutes = _task_turnaround_minutes(task)
            if diff_minutes is None:
                continue
            total_minutes += diff_minutes
            timed_count += 1

        avg_minutes = (total_minutes / timed_count) if timed_count else 0.0
        avg_hours_int = int(avg_minutes // 60)
        avg_minutes_int = int(avg_minutes % 60)
        # Completion rate of active assigned work (0–100, one decimal).
        accuracy = round((completed / assigned) * 100, 1) if assigned else 0.0

        leave_today = leave_today_map.get(staff.id)
        on_leave_today = bool(leave_today)
        leave_type_today = leave_today["leave_type"] if leave_today else None
        leave_label_today = leave_today["leave_label"] if leave_today else None
        blocks_auto_assign = bool(leave_today and leave_today.get("blocks_auto_assign"))

        if blocks_auto_assign:
            load_status = "On leave"
        elif pending >= 8:
            load_status = "Overloaded"
        elif pending >= 3:
            load_status = "Busy"
        else:
            load_status = "Active" if staff.is_active else "Inactive"

        revenue_row = revenue_by_id.get(staff.id, {})
        rows.append(
            {
                "id": staff.id,
                "name": staff.full_name,
                "initials": "".join([part[:1].upper() for part in staff.full_name.split()[:2]])
                or staff.username[:2].upper(),
                "role": staff.get_role_display(),
                "role_key": staff.role,
                "access_scope": getattr(staff, "access_scope", "all") or "all",
                "cases_generated": cases_generated,
                "cases_completed": cases_completed_map.get(staff.id, 0),
                "assigned": assigned,
                "completed": completed,
                "pending": pending,
                "avgTime": f"{avg_hours_int}h {avg_minutes_int:02d}m",
                "avg_turnaround_minutes": round(avg_minutes, 1) if timed_count else 0.0,
                "slaBreach": sla_breach,
                "accuracy": accuracy,
                "auditsPassed": 0,
                "auditsFailed": 0,
                "reassignments": reassign_map.get(staff.id, 0),
                "on_leave_today": on_leave_today,
                "leave_type_today": leave_type_today,
                "leave_label_today": leave_label_today,
                "blocks_auto_assign_today": blocks_auto_assign,
                "pending_on_leave": pending if blocks_auto_assign else 0,
                "loadStatus": load_status,
                "revenue_total": revenue_row.get("revenue_total", 0.0),
                "revenue_30d": revenue_row.get("revenue_window", 0.0),
                "order_revenue": revenue_row.get("order_revenue", 0.0),
                "audit_revenue": revenue_row.get("audit_revenue", 0.0),
                "full_revenue": revenue_row.get("full_revenue", 0.0),
                "paid_cases_total": revenue_row.get("paid_cases_total", 0),
                "paid_cases_30d": revenue_row.get("paid_cases_window", 0),
            }
        )
    return rows
