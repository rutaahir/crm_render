"""
Task assignment service for load-balanced staff assignment.

Respects StaffLeave: full_day/sick excluded; half_day deprioritized (not excluded).
"""
from datetime import date

from django.db.models import Q, Count, Case, When, IntegerField, Value
from django.utils import timezone

from core.models import StaffLeave, StaffUser, Task
from core.services.task_notification_service import notify_staff_task_assigned
from core.services.task_routing_service import resolve_routed_staff


PENDING_STATUSES = ["new", "in_progress", "blocked"]

PRIORITY_ORDER = Case(
    When(priority="urgent", then=4),
    When(priority="high", then=3),
    When(priority="medium", then=2),
    When(priority="low", then=1),
    default=0,
    output_field=IntegerField(),
)


AUTO_ASSIGN_ROLES = ["case_processor", "reviewer", "ops_manager", "support_agent"]
NON_ASSIGNABLE_ROLES = ("admin",)


def staff_can_own_cases(staff) -> bool:
    """System admin can operate on any case, but must never be the assigned owner."""
    if staff is None:
        return False
    if not getattr(staff, "is_active", False):
        return False
    if str(getattr(staff, "access_scope", "") or "") == "easyfly_only":
        return False
    role = str(getattr(staff, "role", "") or "").strip().lower()
    if role in NON_ASSIGNABLE_ROLES:
        return False
    return True


def invalid_assignee_q() -> Q:
    return (
        Q(assigned_staff__isnull=True)
        | Q(assigned_staff__is_active=False)
        | Q(assigned_staff__access_scope="easyfly_only")
        | Q(assigned_staff__role__in=NON_ASSIGNABLE_ROLES)
    )

# Leave types that remove staff from the assignable pool for the day.
EXCLUDED_LEAVE_TYPES = ("full_day", "sick")
# Leave types that remain assignable but are ranked after available staff.
DEPRIORITIZED_LEAVE_TYPES = ("half_day",)


def _resolve_assignment_date(for_date: date | None = None) -> date:
    return for_date or timezone.localdate()


def staff_ids_on_excluded_leave(for_date: date | None = None):
    day = _resolve_assignment_date(for_date)
    return StaffLeave.objects.filter(
        date=day,
        leave_type__in=EXCLUDED_LEAVE_TYPES,
    ).values_list("staff_id", flat=True)


def staff_ids_on_half_day_leave(for_date: date | None = None):
    day = _resolve_assignment_date(for_date)
    return StaffLeave.objects.filter(
        date=day,
        leave_type__in=DEPRIORITIZED_LEAVE_TYPES,
    ).values_list("staff_id", flat=True)


def get_available_staff(roles=None, *, for_date: date | None = None):
    """
    Active FlyOCI staff ordered by: half-day leave last, then least pending load.
    Full-day / sick leave are excluded entirely.
    """
    if roles is None:
        roles = AUTO_ASSIGN_ROLES

    day = _resolve_assignment_date(for_date)
    excluded_ids = list(staff_ids_on_excluded_leave(day))
    half_day_ids = list(staff_ids_on_half_day_leave(day))

    staff = (
        StaffUser.objects.filter(is_active=True, role__in=roles)
        .exclude(access_scope="easyfly_only")
        .exclude(role__in=NON_ASSIGNABLE_ROLES)
        .exclude(id__in=excluded_ids)
        .annotate(
            pending_count=Count(
                "assigned_tasks",
                filter=Q(assigned_tasks__status__in=PENDING_STATUSES),
            ),
            half_day_leave=Case(
                When(id__in=half_day_ids, then=Value(1)),
                default=Value(0),
                output_field=IntegerField(),
            ),
        )
        .order_by("half_day_leave", "pending_count", "id")
    )
    return staff


def get_least_loaded_staff(roles=None, *, for_date: date | None = None):
    staff = get_available_staff(roles, for_date=for_date)
    return staff.first()


def _unassigned_pending_queryset():
    """Tasks eligible for auto-assign: pending status and no eligible FlyOCI assignee."""
    return (
        Task.objects.filter(status__in=PENDING_STATUSES)
        .filter(invalid_assignee_q())
        .select_related("application", "assigned_staff")
        .annotate(priority_rank=PRIORITY_ORDER)
        .order_by("-priority_rank", "deadline", "created_at")
    )


def count_unassigned_pending_tasks() -> int:
    return _unassigned_pending_queryset().count()


def assign_task_if_unassigned(task: Task, *, for_date: date | None = None) -> StaffUser | None:
    """
    Immediately assign one pending unassigned task (routing pin → least-loaded).
    Used so cases never sit unassigned waiting for the Workload Auto-assign button.
    """
    if task is None:
        return None
    if str(getattr(task, "status", "") or "").strip().lower() not in PENDING_STATUSES:
        return None
    if getattr(task, "assigned_staff_id", None):
        current = getattr(task, "assigned_staff", None)
        if staff_can_own_cases(current):
            return current

    application = getattr(task, "application", None)
    if application is None and getattr(task, "application_id", None):
        from core.models import Application

        application = Application.objects.select_related("service", "service__category").filter(id=task.application_id).first()

    assignee = resolve_routed_staff(
        application,
        task_type=getattr(task, "task_type", None),
        for_date=for_date,
    )
    assignment_source = "routing"

    if assignee is None and application is not None:
        other_task = (
            Task.objects.filter(application=application, assigned_staff__isnull=False)
            .exclude(id=task.id)
            .select_related("assigned_staff")
            .exclude(assigned_staff__is_active=False)
            .exclude(assigned_staff__access_scope="easyfly_only")
            .exclude(assigned_staff__role__in=NON_ASSIGNABLE_ROLES)
            .first()
        )
        if other_task and staff_can_own_cases(other_task.assigned_staff):
            assignee = other_task.assigned_staff
            assignment_source = "case_ownership"

    if assignee is None:
        assignee = get_least_loaded_staff(for_date=for_date)
        assignment_source = "auto"
    if not staff_can_own_cases(assignee):
        return None

    task.assigned_staff = assignee
    task.save(update_fields=["assigned_staff", "updated_at"])
    notify_staff_task_assigned(task, assignment_source=assignment_source, staff=assignee)
    return assignee


def auto_assign_unassigned_tasks(
    roles=None,
    *,
    exclude_staff_ids=None,
    exclude_roles=None,
    for_date: date | None = None,
):
    if roles is None:
        roles = AUTO_ASSIGN_ROLES

    exclude_staff_ids = list(exclude_staff_ids or [])
    exclude_roles = list(exclude_roles or [])
    day = _resolve_assignment_date(for_date)

    unassigned_tasks = list(
        _unassigned_pending_queryset().select_related(
            "application",
            "application__service",
            "application__service__category",
            "assigned_staff",
        )
    )
    unassigned_pending_count = len(unassigned_tasks)

    staff_qs = get_available_staff(roles, for_date=day)
    if exclude_roles:
        staff_qs = staff_qs.exclude(role__in=exclude_roles)
    if exclude_staff_ids:
        staff_qs = staff_qs.exclude(id__in=exclude_staff_ids)

    if not unassigned_tasks:
        staff_available = staff_qs.count()
        return {
            "assigned_count": 0,
            "staff_assignments": {},
            "unassigned_pending_count": 0,
            "eligible_staff_count": staff_available,
            "reason": "NO_UNASSIGNED_TASKS" if staff_available else "NO_ELIGIBLE_STAFF",
        }

    staff_list = list(staff_qs)

    if not staff_list:
        return {
            "assigned_count": 0,
            "staff_assignments": {},
            "unassigned_pending_count": unassigned_pending_count,
            "eligible_staff_count": 0,
            "reason": "NO_ELIGIBLE_STAFF",
        }

    # Preserve leave-aware order: half_day already ranked last via get_available_staff.
    # Within each leave tier, keep least-loaded balancing as tasks are assigned.
    pending_counts = {staff.id: int(getattr(staff, "pending_count", 0) or 0) for staff in staff_list}
    half_day_rank = {staff.id: int(getattr(staff, "half_day_leave", 0) or 0) for staff in staff_list}
    staff_by_id = {staff.id: staff for staff in staff_list}

    staff_assignments = {}
    assigned_task_count = 0
    routed_count = 0

    for task in unassigned_tasks:
        assignment_source = "auto"
        routed = resolve_routed_staff(
            getattr(task, "application", None),
            task_type=getattr(task, "task_type", None),
            for_date=day,
        )
        if routed and routed.id in pending_counts:
            assignee = routed
            routed_count += 1
            assignment_source = "routing"
        else:
            application = getattr(task, "application", None)
            if application:
                other_task = (
                    Task.objects.filter(application=application, assigned_staff__isnull=False)
                    .exclude(id=task.id)
                    .select_related("assigned_staff")
                    .exclude(assigned_staff__is_active=False)
                    .exclude(assigned_staff__access_scope="easyfly_only")
                    .exclude(assigned_staff__role__in=NON_ASSIGNABLE_ROLES)
                    .first()
                )
                if other_task and other_task.assigned_staff_id in pending_counts:
                    assignee = staff_by_id[other_task.assigned_staff_id]
                    assignment_source = "case_ownership"

            if assignment_source == "auto":
                least_loaded_id = min(
                    pending_counts,
                    key=lambda sid: (half_day_rank[sid], pending_counts[sid], sid),
                )
                assignee = staff_by_id[least_loaded_id]

        if not staff_can_own_cases(assignee):
            continue
        task.assigned_staff = assignee
        task.save(update_fields=["assigned_staff", "updated_at"])
        pending_counts[assignee.id] += 1
        staff_assignments[assignee.id] = staff_assignments.get(assignee.id, 0) + 1
        assigned_task_count += 1
        notify_staff_task_assigned(
            task,
            assignment_source=assignment_source,
            staff=assignee,
        )

    return {
        "assigned_count": assigned_task_count,
        "staff_assignments": staff_assignments,
        "unassigned_pending_count": max(unassigned_pending_count - assigned_task_count, 0),
        "eligible_staff_count": len(staff_list),
        "routed_count": routed_count,
        "reason": "ASSIGNED" if assigned_task_count else "NO_UNASSIGNED_TASKS",
    }
