"""
Task assignment service for load-balanced staff assignment.
"""
from django.db.models import Q, Count, Case, When, IntegerField
from core.models import StaffUser, Task
from core.services.task_notification_service import notify_staff_task_assigned


PENDING_STATUSES = ["new", "in_progress", "blocked"]

PRIORITY_ORDER = Case(
    When(priority="urgent", then=4),
    When(priority="high", then=3),
    When(priority="medium", then=2),
    When(priority="low", then=1),
    default=0,
    output_field=IntegerField(),
)


AUTO_ASSIGN_ROLES = ['case_processor', 'reviewer', 'ops_manager', 'support_agent']


def get_available_staff(roles=None):
    if roles is None:
        roles = AUTO_ASSIGN_ROLES
    staff = (
        StaffUser.objects.filter(is_active=True, role__in=roles)
        .exclude(access_scope="easyfly_only")
        .annotate(
            pending_count=Count(
                'assigned_tasks',
                filter=Q(assigned_tasks__status__in=PENDING_STATUSES)
            )
        )
        .order_by('pending_count', 'id')
    )
    return staff


def get_least_loaded_staff(roles=None):
    staff = get_available_staff(roles)
    return staff.first()


def _unassigned_pending_queryset():
    """Tasks eligible for auto-assign: pending status and no eligible FlyOCI assignee."""
    return (
        Task.objects.filter(status__in=PENDING_STATUSES)
        .filter(
            Q(assigned_staff__isnull=True)
            | Q(assigned_staff__is_active=False)
            | Q(assigned_staff__access_scope="easyfly_only")
        )
        .select_related("application", "assigned_staff")
        .annotate(priority_rank=PRIORITY_ORDER)
        .order_by('-priority_rank', 'deadline', 'created_at')
    )


def count_unassigned_pending_tasks() -> int:
    return _unassigned_pending_queryset().count()


def auto_assign_unassigned_tasks(
    roles=None,
    *,
    exclude_staff_ids=None,
    exclude_roles=None,
):
    if roles is None:
        roles = AUTO_ASSIGN_ROLES

    exclude_staff_ids = list(exclude_staff_ids or [])
    exclude_roles = list(exclude_roles or [])

    unassigned_tasks = list(_unassigned_pending_queryset())
    unassigned_pending_count = len(unassigned_tasks)

    staff_filter = (
        StaffUser.objects.filter(is_active=True, role__in=roles)
        .exclude(access_scope="easyfly_only")
    )
    if exclude_roles:
        staff_filter = staff_filter.exclude(role__in=exclude_roles)
    if exclude_staff_ids:
        staff_filter = staff_filter.exclude(id__in=exclude_staff_ids)

    if not unassigned_tasks:
        staff_available = staff_filter.count()
        return {
            'assigned_count': 0,
            'staff_assignments': {},
            'unassigned_pending_count': 0,
            'eligible_staff_count': staff_available,
            'reason': 'NO_UNASSIGNED_TASKS' if staff_available else 'NO_ELIGIBLE_STAFF',
        }

    staff_list = list(
        staff_filter
        .annotate(
            pending_count=Count(
                'assigned_tasks',
                filter=Q(assigned_tasks__status__in=PENDING_STATUSES)
            )
        )
        .order_by('pending_count', 'id')
    )

    if not staff_list:
        return {
            'assigned_count': 0,
            'staff_assignments': {},
            'unassigned_pending_count': unassigned_pending_count,
            'eligible_staff_count': 0,
            'reason': 'NO_ELIGIBLE_STAFF',
        }

    pending_counts = {staff.id: staff.pending_count for staff in staff_list}
    staff_by_id = {staff.id: staff for staff in staff_list}

    staff_assignments = {}
    assigned_task_count = 0

    for task in unassigned_tasks:
        least_loaded_id = min(pending_counts, key=lambda sid: (pending_counts[sid], sid))
        least_loaded = staff_by_id[least_loaded_id]
        task.assigned_staff = least_loaded
        task.save(update_fields=['assigned_staff', 'updated_at'])
        pending_counts[least_loaded_id] += 1
        staff_assignments[least_loaded_id] = staff_assignments.get(least_loaded_id, 0) + 1
        assigned_task_count += 1
        notify_staff_task_assigned(task, assignment_source="auto", staff=least_loaded)

    return {
        'assigned_count': assigned_task_count,
        'staff_assignments': staff_assignments,
        'unassigned_pending_count': max(unassigned_pending_count - assigned_task_count, 0),
        'eligible_staff_count': len(staff_list),
        'reason': 'ASSIGNED' if assigned_task_count else 'NO_UNASSIGNED_TASKS',
    }
