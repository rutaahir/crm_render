"""Match TaskRoutingRule → staff for auto-assignment."""

from __future__ import annotations

from datetime import date

from django.utils import timezone

from core.models import Application, StaffLeave, StaffUser, TaskRoutingRule

# Keep in sync with task_assignment_service.EXCLUDED_LEAVE_TYPES
EXCLUDED_LEAVE_TYPES = ("full_day", "sick")


def application_is_express(application: Application | None) -> bool:
    if application is None:
        return False
    code = str(getattr(application, "fee_plan_code", "") or "").strip().lower()
    return (
        code == "express"
        or code.startswith("express")
        or code == "urgent"
        or code.startswith("urgent")
    )


def _staff_ids_on_excluded_leave(for_date: date | None = None):
    day = for_date or timezone.localdate()
    return StaffLeave.objects.filter(
        date=day,
        leave_type__in=EXCLUDED_LEAVE_TYPES,
    ).values_list("staff_id", flat=True)


def _rule_match_score(rule: TaskRoutingRule, application: Application, task_type: str | None) -> int | None:
    """Return specificity score if rule matches, else None."""
    score = 0

    if rule.service_id:
        if not application.service_id or int(application.service_id) != int(rule.service_id):
            return None
        score += 16

    if rule.category_id:
        app_category_id = None
        service = getattr(application, "service", None)
        if service is not None:
            app_category_id = getattr(service, "category_id", None)
        if not app_category_id or int(app_category_id) != int(rule.category_id):
            return None
        score += 8

    express_mode = str(rule.express_mode or "any").strip().lower()
    is_express = application_is_express(application)
    if express_mode == "express_only":
        if not is_express:
            return None
        score += 8
    elif express_mode == "standard_only":
        if is_express:
            return None
        score += 4

    rule_task_type = str(rule.task_type or "").strip().lower()
    if rule_task_type:
        if str(task_type or "").strip().lower() != rule_task_type:
            return None
        score += 8

    rule_case_type = str(rule.case_type or "").strip().lower()
    if rule_case_type:
        if str(getattr(application, "case_type", "") or "").strip().lower() != rule_case_type:
            return None
        score += 4

    rule_country = str(rule.pricing_country_slug or "").strip().lower()
    if rule_country:
        app_country = str(getattr(application, "pricing_country_slug", "") or "").strip().lower()
        if app_country != rule_country:
            return None
        score += 4

    # Prefer higher admin priority as a tie-breaker boost (bounded).
    score += min(int(rule.priority or 0), 1000)
    return score


def find_matching_routing_rule(
    application: Application | None,
    *,
    task_type: str | None = None,
    require_auto_assign: bool = True,
) -> TaskRoutingRule | None:
    if application is None:
        return None

    qs = (
        TaskRoutingRule.objects.filter(is_active=True)
        .select_related("staff", "service", "category")
        .filter(staff__is_active=True)
        .exclude(staff__access_scope="easyfly_only")
        .exclude(staff__role="admin")
    )
    if require_auto_assign:
        qs = qs.filter(auto_assign=True)

    best: TaskRoutingRule | None = None
    best_score = -1
    for rule in qs.order_by("-priority", "-id"):
        score = _rule_match_score(rule, application, task_type)
        if score is None:
            continue
        if score > best_score:
            best = rule
            best_score = score
    return best


def resolve_routed_staff(
    application: Application | None,
    *,
    task_type: str | None = None,
    for_date: date | None = None,
    require_auto_assign: bool = True,
) -> StaffUser | None:
    """
    Return staff pinned by an active routing rule, if available today.
    Respects full-day/sick leave exclusion.
    """
    rule = find_matching_routing_rule(
        application,
        task_type=task_type,
        require_auto_assign=require_auto_assign,
    )
    if not rule or not rule.staff_id:
        return None

    staff = rule.staff
    if not staff or not staff.is_active:
        return None
    if str(getattr(staff, "access_scope", "") or "") == "easyfly_only":
        return None
    if staff.role == "admin":
        return None

    excluded = set(_staff_ids_on_excluded_leave(for_date))
    if staff.id in excluded:
        return None

    return staff


def resolve_assignee_for_application(
    application: Application | None,
    *,
    task_type: str | None = None,
    roles=None,
    for_date: date | None = None,
) -> StaffUser | None:
    """Routing pin first, then least-loaded fallback."""
    routed = resolve_routed_staff(application, task_type=task_type, for_date=for_date)
    if routed:
        return routed
    # Lazy import avoids circular dependency with task_assignment_service.
    from core.services.task_assignment_service import get_least_loaded_staff

    return get_least_loaded_staff(roles=roles, for_date=for_date)


def backfill_unassigned_tasks_for_rule(rule: TaskRoutingRule, *, for_date: date | None = None) -> dict:
    """
    Assign matching unassigned open tasks to the rule's staff (if available).
    Called when an admin creates/updates an active auto-assign rule.
    """
    from core.models import Task
    from core.services.task_notification_service import notify_staff_task_assigned

    if not rule or not rule.is_active or not rule.auto_assign or not rule.staff_id:
        return {"assigned_count": 0, "reason": "RULE_INACTIVE"}

    staff = rule.staff
    if not staff or not staff.is_active:
        return {"assigned_count": 0, "reason": "STAFF_UNAVAILABLE"}
    if str(getattr(staff, "access_scope", "") or "") == "easyfly_only" or staff.role == "admin":
        return {"assigned_count": 0, "reason": "STAFF_UNAVAILABLE"}
    excluded = set(_staff_ids_on_excluded_leave(for_date))
    if staff.id in excluded:
        return {"assigned_count": 0, "reason": "STAFF_ON_LEAVE"}

    qs = (
        Task.objects.filter(status__in=["new", "in_progress", "blocked"], assigned_staff__isnull=True)
        .select_related("application", "application__service", "application__service__category")
        .order_by("id")
    )
    if rule.service_id:
        qs = qs.filter(application__service_id=rule.service_id)
    if rule.category_id:
        qs = qs.filter(application__service__category_id=rule.category_id)
    if rule.case_type:
        qs = qs.filter(application__case_type__iexact=rule.case_type)
    if rule.task_type:
        qs = qs.filter(task_type=rule.task_type)

    assigned_count = 0
    for task in qs:
        app = getattr(task, "application", None)
        if app is None:
            continue
        winner = find_matching_routing_rule(app, task_type=task.task_type, require_auto_assign=True)
        if not winner or winner.id != rule.id:
            continue
        # Express mode already evaluated inside find_matching_routing_rule.
        task.assigned_staff = staff
        task.save(update_fields=["assigned_staff", "updated_at"])
        notify_staff_task_assigned(task, assignment_source="routing", staff=staff)
        assigned_count += 1

    return {
        "assigned_count": assigned_count,
        "reason": "ASSIGNED" if assigned_count else "NO_MATCHING_TASKS",
        "staff_id": staff.id,
    }
