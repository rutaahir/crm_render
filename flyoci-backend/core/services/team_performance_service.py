"""Team performance metrics for admin dashboard (period-scoped)."""
from collections import defaultdict
from datetime import datetime, time, timedelta

from django.utils import timezone

from core.models import Application, Task
from core.services.staff_revenue_service import build_application_staff_attribution

PERIOD_ALIASES = {
    "day": "day",
    "daily": "day",
    "today": "day",
    "week": "week",
    "weekly": "week",
    "month": "month",
    "monthly": "month",
    "all": "all",
    "all_time": "all",
}

PERIOD_LABELS = {
    "day": "Today",
    "week": "Last 7 days",
    "month": "Last 30 days",
    "all": "All time",
}

PERIOD_WINDOW_DAYS = {
    "day": 1,
    "week": 7,
    "month": 30,
    "all": None,
}


def resolve_team_period(raw: str | None) -> tuple[str, timezone.datetime | None, int | None, str]:
    key = PERIOD_ALIASES.get(str(raw or "month").strip().lower(), "month")
    now = timezone.now()
    if key == "day":
        today = timezone.localdate()
        window_start = timezone.make_aware(datetime.combine(today, time.min))
    elif key == "week":
        window_start = now - timedelta(days=7)
    elif key == "month":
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


def build_staff_team_performance(
    staff_rows,
    *,
    window_start,
    revenue_by_id: dict[int, dict],
) -> list[dict]:
    now_ts = timezone.now()
    cases_completed_map = _cases_completed_by_staff(window_start)

    rows: list[dict] = []
    for staff in staff_rows:
        staff_tasks = Task.objects.filter(assigned_staff=staff)
        if window_start is not None:
            staff_tasks = staff_tasks.filter(created_at__gte=window_start)

        assigned = staff_tasks.count()
        cases_generated = staff_tasks.values("application_id").distinct().count()
        completed_qs = staff_tasks.filter(status="completed")
        if window_start is not None:
            completed_qs = completed_qs.filter(updated_at__gte=window_start)
        completed = completed_qs.count()
        pending = staff_tasks.filter(status__in=["new", "in_progress", "blocked"]).count()

        sla_breach = staff_tasks.filter(
            deadline__isnull=False,
            deadline__lt=now_ts,
        ).exclude(status="completed").count()

        completed_tasks = completed_qs.only("created_at", "updated_at")
        total_minutes = 0.0
        timed_count = 0
        for task in completed_tasks:
            diff_minutes = (task.updated_at - task.created_at).total_seconds() / 60
            if diff_minutes >= 0:
                total_minutes += diff_minutes
                timed_count += 1

        avg_minutes = (total_minutes / timed_count) if timed_count else 0.0
        avg_hours_int = int(avg_minutes // 60)
        avg_minutes_int = int(avg_minutes % 60)
        accuracy = round((completed / assigned) * 100, 1) if assigned else 0.0

        audit_tasks = staff_tasks.filter(task_type="document_review")
        staff_audits_passed = audit_tasks.filter(status="completed").count()
        staff_audits_failed = audit_tasks.exclude(status="completed").count()

        if pending >= 8:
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
                "slaBreach": sla_breach,
                "accuracy": accuracy,
                "auditsPassed": staff_audits_passed,
                "auditsFailed": staff_audits_failed,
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
