"""
Task assignment service for load-balanced staff assignment.
"""
from django.db.models import Q, Count
from core.models import StaffUser, Task


PENDING_STATUSES = ["new", "in_progress", "blocked"]


def get_available_staff(roles=None):
    """
    Get list of available staff members ordered by pending task count (ascending).
    
    Args:
        roles: List of role strings to filter by. Defaults to operational staff.
               If None, uses ['case_processor', 'reviewer', 'ops_manager']
    
    Returns:
        QuerySet of StaffUser ordered by pending task count
    """
    if roles is None:
        roles = ['case_processor', 'reviewer', 'ops_manager']
    
    # Get pending task count per staff member
    staff = (
        StaffUser.objects.filter(is_active=True, role__in=roles)
        .annotate(pending_count=Count('assigned_tasks', filter=Q(assigned_tasks__status__in=PENDING_STATUSES)))
        .order_by('pending_count', 'id')  # Secondary sort by ID for deterministic ordering
    )
    return staff


def get_least_loaded_staff(roles=None):
    """
    Get the staff member with the fewest pending tasks.
    
    Args:
        roles: List of role strings to filter by. Defaults to operational staff.
               If None, uses ['case_processor', 'reviewer', 'ops_manager']
    
    Returns:
        StaffUser instance with the fewest pending tasks, or None if no staff available
    """
    staff = get_available_staff(roles)
    return staff.first()


def auto_assign_unassigned_tasks(roles=None):
    """
    Distribute all unassigned tasks evenly across available staff.
    
    Args:
        roles: List of role strings to filter by. Defaults to operational staff.
               If None, uses ['case_processor', 'reviewer', 'ops_manager']
    
    Returns:
        dict with keys 'assigned_count' and 'staff_assignments' (dict of staff_id -> count)
    """
    if roles is None:
        roles = ['case_processor', 'reviewer', 'ops_manager']
    
    # Get all unassigned tasks
    unassigned_tasks = Task.objects.filter(assigned_staff__isnull=True, status__in=PENDING_STATUSES).order_by('created_at')
    
    if not unassigned_tasks.exists():
        return {'assigned_count': 0, 'staff_assignments': {}}
    
    # Get available staff and their current workload
    staff_list = get_available_staff(roles)
    staff_list = list(staff_list)  # Convert to list to allow indexing
    
    if not staff_list:
        return {'assigned_count': 0, 'staff_assignments': {}}
    
    # Distribute tasks round-robin style based on current load
    staff_assignments = {}
    assigned_task_count = 0
    for idx, task in enumerate(unassigned_tasks):
        # Always pick the least loaded staff at this moment
        least_loaded = get_least_loaded_staff(roles)
        if least_loaded:
            task.assigned_staff = least_loaded
            task.save()
            staff_assignments[least_loaded.id] = staff_assignments.get(least_loaded.id, 0) + 1
            assigned_task_count += 1
    
    return {
        'assigned_count': assigned_task_count,
        'staff_assignments': staff_assignments
    }


