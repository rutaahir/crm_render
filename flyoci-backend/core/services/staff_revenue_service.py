"""
Attribute realized revenue to staff based on the latest task assignment per application.
"""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone

from core.models import Application, Order, Task


def full_payment_amount_major(app: Application) -> Decimal:
    if app.service_total_pence:
        service_total = Decimal(app.service_total_pence) / Decimal("100")
    elif getattr(app, "service", None) and getattr(app.service, "total_fee", None) is not None:
        service_total = Decimal(str(app.service.total_fee))
    else:
        service_total = Decimal("0")
    audit_credit = Decimal(app.audit_credit_pence or 0) / Decimal("100")
    return max(service_total - audit_credit, Decimal("0"))


def paid_order_application_ids() -> set[int]:
    """Application IDs that already have at least one paid Order (avoid double-counting full payments)."""
    return set(
        Order.objects.filter(order_status="paid", application_id__isnull=False).values_list(
            "application_id", flat=True
        )
    )


def format_day_chart_label(value: date) -> str:
    """Unique short day label for charts (avoids Mon/Mon collisions across weeks)."""
    return value.strftime("%d %b")


def format_month_chart_label(value: date) -> str:
    """Unique month label including year (avoids Jan/Jan across year boundaries)."""
    return value.strftime("%b %y")


def build_service_revenue_breakdown(
    service_amounts: dict[str, Decimal | float],
    *,
    top_n: int = 4,
) -> list[dict]:
    """Top services by amount, with a single Other bucket so pie shares stay distinct and sum sensibly."""
    normalized: list[tuple[str, float]] = []
    for name, amount in service_amounts.items():
        value = float(amount or 0)
        if value <= 0:
            continue
        label = (name or "Other").strip() or "Other"
        normalized.append((label, value))

    if not normalized:
        return []

    # Merge duplicate labels (case-insensitive) so pie slices don't overlap by name.
    merged: dict[str, float] = {}
    display_name: dict[str, str] = {}
    for label, value in normalized:
        key = label.casefold()
        merged[key] = merged.get(key, 0.0) + value
        display_name.setdefault(key, label)

    ranked = sorted(
        ((display_name[k], v) for k, v in merged.items()),
        key=lambda item: item[1],
        reverse=True,
    )
    top = ranked[:top_n]
    rest = ranked[top_n:]
    other_total = sum(amount for _, amount in rest)
    rows = list(top)
    if other_total > 0:
        rows.append(("Other", other_total))

    service_total = sum(amount for _, amount in rows)
    breakdown = []
    for service_name, service_amount in rows:
        share = round((service_amount / service_total) * 100, 1) if service_total else 0
        breakdown.append(
            {
                "name": service_name,
                "value": share,
                "amount": round(service_amount, 2),
            }
        )
    return breakdown


def build_application_staff_attribution() -> dict[int, int]:
    """Map application_id -> staff_user_id from most recently updated assigned task."""
    app_to_staff: dict[int, int] = {}
    rows = (
        Task.objects.filter(assigned_staff_id__isnull=False)
        .order_by("application_id", "-updated_at", "-id")
        .values_list("application_id", "assigned_staff_id")
    )
    for application_id, staff_id in rows:
        if application_id not in app_to_staff:
            app_to_staff[application_id] = staff_id
    return app_to_staff


def _application_matches_non_evisa_filter(app: Application) -> bool:
    case_type = str(app.case_type or "").lower()
    service_type = ""
    if getattr(app, "service", None):
        service_type = str(getattr(app.service, "service_type", "") or "").lower()
    if case_type == "evisa" or service_type.startswith("evisa"):
        return False
    return True


def calculate_staff_revenue_metrics(
    *,
    window_days: int | None = 30,
    window_start=None,
    window_end=None,
    service_name: str | None = None,
) -> tuple[dict[int, dict], dict]:
    """
    Returns (per_staff_metrics, summary).

    per_staff_metrics[staff_id] keys:
      revenue_total, revenue_window, order_revenue, audit_revenue, full_revenue,
      paid_cases_total, paid_cases_window
    """
    attribution = build_application_staff_attribution()
    order_app_ids = paid_order_application_ids()
    if window_start is None and window_days is not None:
        window_start = timezone.now() - timezone.timedelta(days=window_days)

    def empty_bucket():
        return {
            "revenue_total": Decimal("0"),
            "revenue_window": Decimal("0"),
            "order_revenue": Decimal("0"),
            "audit_revenue": Decimal("0"),
            "full_revenue": Decimal("0"),
            "paid_cases_total": set(),
            "paid_cases_window": set(),
        }

    by_staff: dict[int, dict] = defaultdict(empty_bucket)
    unattributed = {
        "revenue_total": Decimal("0"),
        "revenue_window": Decimal("0"),
    }

    def in_window(dt) -> bool:
        if dt is None:
            return False
        if window_start is not None and dt < window_start:
            return False
        if window_end is not None and dt > window_end:
            return False
        return True

    def matches_service(app) -> bool:
        if not service_name:
            return True
        return str(getattr(getattr(app, "service", None), "service_name", "") or "") == service_name

    def credit(staff_id: int | None, amount: Decimal, paid_at, bucket: str):
        if amount <= 0:
            return
        if staff_id:
            row = by_staff[staff_id]
            row["revenue_total"] += amount
            row[bucket] += amount
            row["paid_cases_total"].add(paid_at[1])
            if in_window(paid_at[0]):
                row["revenue_window"] += amount
                row["paid_cases_window"].add(paid_at[1])
        else:
            unattributed["revenue_total"] += amount
            if in_window(paid_at[0]):
                unattributed["revenue_window"] += amount

    paid_orders = Order.objects.filter(order_status="paid").select_related("application", "application__service")
    for order in paid_orders:
        app = order.application
        if not app or not _application_matches_non_evisa_filter(app) or not matches_service(app):
            continue
        amount = Decimal(order.final_amount or 0)
        staff_id = attribution.get(app.id)
        credit(staff_id, amount, (order.updated_at, app.id), "order_revenue")

    audit_apps = Application.objects.filter(
        ~Q(case_type="evisa"),
        ~Q(service__service_type__startswith="evisa"),
        audit_fee_paid=True,
        audit_fee_paid_at__isnull=False,
    ).select_related("service")
    for app in audit_apps:
        if not matches_service(app):
            continue
        amount = Decimal(app.audit_fee_pence or 0) / Decimal("100")
        staff_id = attribution.get(app.id)
        credit(staff_id, amount, (app.audit_fee_paid_at, app.id), "audit_revenue")

    full_apps = Application.objects.select_related("service").filter(
        ~Q(case_type="evisa"),
        ~Q(service__service_type__startswith="evisa"),
        Q(payment_confirmed=True) | Q(full_payment_status="paid"),
        payment_confirmed_at__isnull=False,
    )
    for app in full_apps:
        if not matches_service(app):
            continue
        # Paid Order already counted this application — skip overlapping full payment.
        if app.id in order_app_ids:
            continue
        amount = full_payment_amount_major(app)
        staff_id = attribution.get(app.id)
        credit(staff_id, amount, (app.payment_confirmed_at, app.id), "full_revenue")

    formatted: dict[int, dict] = {}
    for staff_id, row in by_staff.items():
        formatted[staff_id] = {
            "revenue_total": float(row["revenue_total"]),
            "revenue_window": float(row["revenue_window"]),
            "order_revenue": float(row["order_revenue"]),
            "audit_revenue": float(row["audit_revenue"]),
            "full_revenue": float(row["full_revenue"]),
            "paid_cases_total": len(row["paid_cases_total"]),
            "paid_cases_window": len(row["paid_cases_window"]),
        }

    summary = {
        "window_days": window_days,
        "unattributed_revenue_total": float(unattributed["revenue_total"]),
        "unattributed_revenue_window": float(unattributed["revenue_window"]),
        "attribution_note": (
            "Revenue is credited to the staff member on the latest assigned task for each application. "
            "Paid orders are preferred over duplicate full-payment rows."
        ),
    }
    return formatted, summary


def _collect_staff_payment_events(staff_id: int) -> list[tuple]:
    """Return (paid_at, amount, bucket, service_name, application_id) for one staff member."""
    attribution = build_application_staff_attribution()
    order_app_ids = paid_order_application_ids()
    events = []

    paid_orders = Order.objects.filter(order_status="paid").select_related("application", "application__service")
    for order in paid_orders:
        app = order.application
        if not app or not _application_matches_non_evisa_filter(app):
            continue
        if attribution.get(app.id) != staff_id:
            continue
        service_name = getattr(getattr(app, "service", None), "service_name", "") or "Other"
        amount = Decimal(order.final_amount or 0)
        if amount > 0 and order.updated_at:
            events.append((order.updated_at, amount, "order_revenue", service_name, app.id))

    audit_apps = Application.objects.filter(
        ~Q(case_type="evisa"),
        ~Q(service__service_type__startswith="evisa"),
        audit_fee_paid=True,
        audit_fee_paid_at__isnull=False,
    ).select_related("service")
    for app in audit_apps:
        if attribution.get(app.id) != staff_id:
            continue
        amount = Decimal(app.audit_fee_pence or 0) / Decimal("100")
        if amount > 0 and app.audit_fee_paid_at:
            events.append((app.audit_fee_paid_at, amount, "audit_revenue", "Assessment Fee", app.id))

    full_apps = Application.objects.select_related("service").filter(
        ~Q(case_type="evisa"),
        ~Q(service__service_type__startswith="evisa"),
        Q(payment_confirmed=True) | Q(full_payment_status="paid"),
        payment_confirmed_at__isnull=False,
    )
    for app in full_apps:
        if attribution.get(app.id) != staff_id:
            continue
        if app.id in order_app_ids:
            continue
        amount = full_payment_amount_major(app)
        service_name = getattr(getattr(app, "service", None), "service_name", "") or "Other"
        if amount > 0 and app.payment_confirmed_at:
            events.append((app.payment_confirmed_at, amount, "full_revenue", service_name, app.id))

    return events


def calculate_staff_revenue_dashboard(staff_id: int, *, window_days: int = 30) -> dict:
    """Daily trend, service split, and KPIs for a single staff member."""
    today = timezone.localdate()
    seven_days_ago = today - timedelta(days=6)
    window_start = timezone.now() - timedelta(days=window_days)

    month_cursor = today.replace(day=1)
    month_starts = []
    for _ in range(6):
        month_starts.append(month_cursor)
        if month_cursor.month == 1:
            month_cursor = month_cursor.replace(year=month_cursor.year - 1, month=12)
        else:
            month_cursor = month_cursor.replace(month=month_cursor.month - 1)
    month_starts = list(reversed(month_starts))

    events = _collect_staff_payment_events(staff_id)

    daily_map: dict = defaultdict(float)
    monthly_map: dict = defaultdict(float)
    service_amounts: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
    revenue_total = Decimal("0")
    revenue_window = Decimal("0")
    revenue_today = Decimal("0")
    order_revenue = Decimal("0")
    audit_revenue = Decimal("0")
    full_revenue = Decimal("0")
    paid_cases_total: set[int] = set()
    paid_cases_window: set[int] = set()

    for paid_at, amount, bucket, service_name, application_id in events:
        paid_day = timezone.localdate(paid_at)
        paid_month = paid_day.replace(day=1)
        revenue_total += amount
        service_amounts[service_name] += amount
        if bucket == "order_revenue":
            order_revenue += amount
        elif bucket == "audit_revenue":
            audit_revenue += amount
        else:
            full_revenue += amount

        if paid_day >= seven_days_ago:
            daily_map[paid_day] += float(amount)
        if paid_month >= month_starts[0]:
            monthly_map[paid_month] += float(amount)
        if paid_day == today:
            revenue_today += amount
        paid_cases_total.add(application_id)
        if paid_at >= window_start:
            revenue_window += amount
            paid_cases_window.add(application_id)

    daily_revenue = []
    running_actuals: list[float] = []
    for offset in range(7):
        date_value = seven_days_ago + timedelta(days=offset)
        actual = round(daily_map.get(date_value, 0.0), 2)
        running_actuals.append(actual)
        window = running_actuals[-3:]
        expected = round(sum(window) / len(window), 2) if window else 0.0
        daily_revenue.append(
            {
                "day": format_day_chart_label(date_value),
                "day_key": date_value.isoformat(),
                "actual": actual,
                "expected": expected,
            }
        )

    monthly_revenue = [
        {
            "month": format_month_chart_label(m),
            "month_key": m.isoformat(),
            "revenue": round(monthly_map.get(m, 0.0), 2),
        }
        for m in month_starts
    ]

    return {
        "kpi_snapshot": {
            "revenue_today": float(revenue_today),
            "revenue_30d": float(revenue_window),
            "revenue_total": float(revenue_total),
            "order_revenue": float(order_revenue),
            "audit_revenue": float(audit_revenue),
            "full_revenue": float(full_revenue),
            "paid_cases_total": len(paid_cases_total),
            "paid_cases_30d": len(paid_cases_window),
        },
        "daily_revenue": daily_revenue,
        "monthly_revenue": monthly_revenue,
        "service_revenue_breakdown": build_service_revenue_breakdown(service_amounts),
        "attribution_note": (
            "Revenue credited to you from cases where you are on the latest assigned task. "
            "Paid orders are preferred over duplicate full-payment rows."
        ),
    }
