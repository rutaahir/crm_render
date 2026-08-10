"""
Staff case/task object isolation.

Managers (admin, ops_manager) keep full visibility.
Line staff (case_processor, reviewer, support_agent) may only access:
- tasks currently assigned to them
- applications they are or were assigned on via tasks (matches pipeline list filter)
"""

from __future__ import annotations

from typing import Any

from django.db.models import QuerySet

STAFF_CASE_MANAGER_ROLES = frozenset({"admin", "ops_manager"})
STAFF_CASE_ISOLATION_ROLES = frozenset({"case_processor", "reviewer", "support_agent"})


def normalize_staff_role(user: Any) -> str:
	return str(getattr(user, "role", "") or "").strip().lower()


def staff_is_case_manager(user: Any) -> bool:
	from core.models import StaffUser

	return isinstance(user, StaffUser) and normalize_staff_role(user) in STAFF_CASE_MANAGER_ROLES


def staff_requires_case_isolation(user: Any) -> bool:
	from core.models import StaffUser

	return isinstance(user, StaffUser) and normalize_staff_role(user) in STAFF_CASE_ISOLATION_ROLES


def staff_has_application_assignment(staff_user: Any, application_id: int) -> bool:
	from core.models import Task

	return Task.objects.filter(application_id=application_id, assigned_staff_id=staff_user.id).exists()


def staff_can_access_application(user: Any, application: Any) -> bool:
	from core.models import StaffUser

	if not isinstance(user, StaffUser) or application is None:
		return False
	if staff_is_case_manager(user):
		return True
	if staff_requires_case_isolation(user):
		return staff_has_application_assignment(user, application.id)
	return False


def staff_can_access_task(user: Any, task: Any) -> bool:
	"""Match TaskListAPIView: non-managers only see tasks assigned to themselves."""
	from core.models import StaffUser

	if not isinstance(user, StaffUser) or task is None:
		return False
	if staff_is_case_manager(user):
		return True
	return task.assigned_staff_id is not None and int(task.assigned_staff_id) == int(user.id)


def filter_applications_for_staff(queryset: QuerySet, staff_user: Any) -> QuerySet:
	"""Apply the same visibility rules as ApplicationListCreateAPIView for staff."""
	if staff_is_case_manager(staff_user):
		return queryset
	if staff_requires_case_isolation(staff_user):
		return queryset.filter(tasks__assigned_staff_id=staff_user.id).distinct()
	return queryset.none()


def assigned_application_ids_for_staff(staff_user: Any) -> QuerySet:
	from core.models import Task

	return (
		Task.objects.filter(assigned_staff_id=staff_user.id)
		.values_list("application_id", flat=True)
		.distinct()
	)
