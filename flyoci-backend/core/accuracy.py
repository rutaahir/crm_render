from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from core.models import AdminAlert, StaffAccuracySnapshot, StaffPerformanceLog, StaffUser


SLA_HOURS_BY_ACTION = {
    "audit": 4,
    "document_review": 24,
    "submission": 48,
}


@dataclass(frozen=True)
class AccuracyWindow:
    from_date: date
    to_date: date


def _to_local_date(value: date | datetime | str) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return timezone.localtime(value).date() if timezone.is_aware(value) else value.date()
    return date.fromisoformat(str(value))


def _percent(numerator: int, denominator: int) -> float:
    if denominator <= 0:
        return 0.0
    return round((numerator / denominator) * 100, 2)


def _clamp_percent(value: float) -> float:
    return round(max(0.0, min(100.0, value)), 2)


def _badge_for_score(score: float) -> str:
    if score >= 90:
        return "Excellent"
    if score >= 75:
        return "Good"
    return "Needs Improvement"


def _range_bounds(window: AccuracyWindow) -> tuple[datetime, datetime]:
    start_dt = timezone.make_aware(datetime.combine(window.from_date, time.min))
    end_dt = timezone.make_aware(datetime.combine(window.to_date, time.max))
    return start_dt, end_dt


def _window(from_date: date | datetime | str, to_date: date | datetime | str) -> AccuracyWindow:
    parsed_from = _to_local_date(from_date)
    parsed_to = _to_local_date(to_date)
    if parsed_from > parsed_to:
        parsed_from, parsed_to = parsed_to, parsed_from
    return AccuracyWindow(from_date=parsed_from, to_date=parsed_to)


def log_staff_performance_action(
    *,
    staff: StaffUser,
    application_id: int,
    action_type: str,
    was_accurate: bool = True,
    completed_at: datetime | None = None,
    correction_cause: str | None = None,
    started_at: datetime | None = None,
    notes: str = "",
) -> StaffPerformanceLog:
    now_ts = timezone.now()
    completed_value = completed_at or now_ts
    started_value = started_at or completed_value
    sla_deadline = None
    sla_hours = SLA_HOURS_BY_ACTION.get(action_type)
    if sla_hours:
        sla_deadline = started_value + timedelta(hours=sla_hours)

    return StaffPerformanceLog.objects.create(
        staff=staff,
        application_id=application_id,
        action_type=action_type,
        was_accurate=was_accurate,
        sla_deadline=sla_deadline,
        completed_at=completed_value,
        correction_cause=correction_cause,
        notes=(notes or "")[:255],
    )


def mark_previous_actions_inaccurate_for_staff_error(
    *,
    application_id: int,
    staff: StaffUser | None = None,
    action_types: tuple[str, ...] = ("audit", "form_fill"),
) -> int:
    qs = StaffPerformanceLog.objects.filter(
        application_id=application_id,
        action_type__in=action_types,
        was_accurate=True,
    )
    if staff is not None:
        qs = qs.filter(staff=staff)

    return qs.update(was_accurate=False, correction_cause="staff_error", updated_at=timezone.now())


def calculate_accuracy_score(staff_id: int, from_date: date | datetime | str, to_date: date | datetime | str) -> dict:
    window = _window(from_date, to_date)
    start_dt, end_dt = _range_bounds(window)

    logs = StaffPerformanceLog.objects.filter(
        staff_id=staff_id,
        timestamp__gte=start_dt,
        timestamp__lte=end_dt,
    )

    audit_total = logs.filter(action_type="audit").count()
    audit_accurate = logs.filter(action_type="audit", was_accurate=True).count()
    audit_accuracy = _percent(audit_accurate, audit_total)

    form_total = logs.filter(action_type="form_fill").count()
    form_accurate = logs.filter(action_type="form_fill", was_accurate=True).count()
    form_fill_accuracy = _percent(form_accurate, form_total)

    sla_logs = logs.filter(action_type__in=SLA_HOURS_BY_ACTION.keys(), completed_at__isnull=False, sla_deadline__isnull=False)
    sla_total = sla_logs.count()
    sla_met = sla_logs.filter(completed_at__lte=F("sla_deadline")).count()
    sla_compliance = _percent(sla_met, sla_total)

    total_cases = logs.values("application_id").distinct().count()
    corrections_staff_error = logs.filter(correction_cause="staff_error").values("application_id").distinct().count()
    correction_rate_score = (
        _clamp_percent(100 - _percent(corrections_staff_error, total_cases))
        if total_cases > 0
        else 0.0
    )

    overall_accuracy = _clamp_percent(
        (audit_accuracy * 0.40)
        + (form_fill_accuracy * 0.30)
        + (sla_compliance * 0.20)
        + (correction_rate_score * 0.10)
    )

    return {
        "audit_accuracy": audit_accuracy,
        "form_fill_accuracy": form_fill_accuracy,
        "sla_compliance": sla_compliance,
        "correction_rate_score": correction_rate_score,
        "overall_accuracy": overall_accuracy,
        "badge": _badge_for_score(overall_accuracy),
        "period": {"from": window.from_date.isoformat(), "to": window.to_date.isoformat()},
    }


def calculate_rank_for_period(staff_id: int, from_date: date | datetime | str, to_date: date | datetime | str) -> int:
    active_staff_ids = list(StaffUser.objects.filter(is_active=True).values_list("id", flat=True))
    if not active_staff_ids:
        return 0

    scores: list[tuple[int, float]] = []
    for sid in active_staff_ids:
        result = calculate_accuracy_score(sid, from_date, to_date)
        scores.append((sid, float(result["overall_accuracy"])))

    scores.sort(key=lambda item: item[1], reverse=True)
    for index, (sid, _score) in enumerate(scores, start=1):
        if sid == staff_id:
            return index
    return 0


def list_all_staff_accuracy(from_date: date | datetime | str, to_date: date | datetime | str) -> list[dict]:
    rows: list[dict] = []
    staff_members = StaffUser.objects.filter(is_active=True).order_by("full_name")
    for staff in staff_members:
        metrics = calculate_accuracy_score(staff.id, from_date, to_date)
        rows.append(
            {
                "staff_id": staff.id,
                "staff_name": staff.full_name,
                "staff_role": staff.role,
                **metrics,
            }
        )

    rows.sort(key=lambda item: float(item.get("overall_accuracy", 0.0)), reverse=True)
    for index, row in enumerate(rows, start=1):
        row["rank"] = index
    return rows


@transaction.atomic
def save_daily_accuracy_snapshots(snapshot_day: date | None = None) -> list[StaffAccuracySnapshot]:
    target_day = snapshot_day or timezone.localdate()
    snapshots: list[StaffAccuracySnapshot] = []

    staff_members = StaffUser.objects.filter(is_active=True).exclude(role="admin")
    for staff in staff_members:
        result = calculate_accuracy_score(staff.id, target_day, target_day)
        snapshot, _created = StaffAccuracySnapshot.objects.update_or_create(
            staff=staff,
            snapshot_date=target_day,
            defaults={
                "audit_accuracy": Decimal(str(result["audit_accuracy"])),
                "form_fill_accuracy": Decimal(str(result["form_fill_accuracy"])),
                "sla_compliance": Decimal(str(result["sla_compliance"])),
                "correction_rate_score": Decimal(str(result["correction_rate_score"])),
                "overall_accuracy": Decimal(str(result["overall_accuracy"])),
                "badge": result["badge"],
            },
        )
        snapshots.append(snapshot)

        if float(result["overall_accuracy"]) < 75:
            _upsert_low_accuracy_alert(staff=staff, snapshot_date=target_day, overall_accuracy=float(result["overall_accuracy"]))

    return snapshots


def _upsert_low_accuracy_alert(*, staff: StaffUser, snapshot_date: date, overall_accuracy: float) -> None:
    key = f"staff-accuracy-low:{staff.id}:{snapshot_date.isoformat()}"
    now_ts = timezone.now()
    AdminAlert.objects.update_or_create(
        key=key,
        defaults={
            "alert_type": "system",
            "severity": "high",
            "status": "open",
            "title": f"Low staff accuracy: {staff.full_name}",
            "message": (
                f"{staff.full_name} has an accuracy score of {overall_accuracy:.2f}% "
                f"for {snapshot_date.isoformat()}."
            ),
            "source_reference": f"staff:{staff.id}",
            "metadata": {
                "staff_id": staff.id,
                "staff_name": staff.full_name,
                "score": overall_accuracy,
                "snapshot_date": snapshot_date.isoformat(),
                "audience": ["admin", "ops_manager"],
            },
            "occurrences": 1,
            "first_seen_at": now_ts,
            "last_seen_at": now_ts,
        },
    )
