"""
Staff case/task object isolation.

Managers (admin, ops_manager) keep full visibility.

Line staff (case_processor, reviewer, support_agent) may only access cases they
currently own — same rule as Overview "Assigned staff":
  1) assignee of the newest open task (new / in_progress / blocked)
  2) else assignee of the newest task of any status

Leftover tasks assigned to someone else on a case Parita owns must not appear
in Spartan's My Cases.
"""

from __future__ import annotations

from typing import Any

from django.db.models import OuterRef, QuerySet, Subquery
from django.db.models.functions import Coalesce

STAFF_CASE_MANAGER_ROLES = frozenset({"admin", "ops_manager"})
STAFF_CASE_ISOLATION_ROLES = frozenset({"case_processor", "reviewer", "support_agent"})
OPEN_TASK_STATUSES = ("new", "in_progress", "blocked")


def normalize_staff_role(user: Any) -> str:
	return str(getattr(user, "role", "") or "").strip().lower()


def staff_is_case_manager(user: Any) -> bool:
	from core.models import StaffUser

	return isinstance(user, StaffUser) and normalize_staff_role(user) in STAFF_CASE_MANAGER_ROLES


def staff_requires_case_isolation(user: Any) -> bool:
	from core.models import StaffUser

	return isinstance(user, StaffUser) and normalize_staff_role(user) in STAFF_CASE_ISOLATION_ROLES


def _primary_assignee_subquery(*, application_fk: str = "pk"):
	"""Newest open-task assignee, else newest any-task assignee (matches Overview)."""
	from core.models import Task

	open_assignee = (
		Task.objects.filter(
			application_id=OuterRef(application_fk),
			assigned_staff_id__isnull=False,
			status__in=list(OPEN_TASK_STATUSES),
		)
		.order_by("-updated_at", "-id")
		.values("assigned_staff_id")[:1]
	)
	any_assignee = (
		Task.objects.filter(
			application_id=OuterRef(application_fk),
			assigned_staff_id__isnull=False,
		)
		.order_by("-updated_at", "-id")
		.values("assigned_staff_id")[:1]
	)
	return Coalesce(Subquery(open_assignee), Subquery(any_assignee))


def get_application_primary_assignee_id(application_id: int) -> int | None:
	from core.models import Task

	open_task = (
		Task.objects.filter(
			application_id=application_id,
			assigned_staff_id__isnull=False,
			status__in=list(OPEN_TASK_STATUSES),
		)
		.order_by("-updated_at", "-id")
		.values_list("assigned_staff_id", flat=True)
		.first()
	)
	if open_task is not None:
		return int(open_task)

	any_task = (
		Task.objects.filter(
			application_id=application_id,
			assigned_staff_id__isnull=False,
		)
		.order_by("-updated_at", "-id")
		.values_list("assigned_staff_id", flat=True)
		.first()
	)
	return int(any_task) if any_task is not None else None


def staff_is_primary_assignee(staff_user: Any, application_id: int) -> bool:
	primary_id = get_application_primary_assignee_id(application_id)
	if primary_id is None:
		return False
	return int(primary_id) == int(staff_user.id)


def staff_has_application_assignment(staff_user: Any, application_id: int) -> bool:
	"""Backward-compatible name: current case owner only (not historical)."""
	return staff_is_primary_assignee(staff_user, application_id)


def staff_can_access_application(user: Any, application: Any) -> bool:
	from core.models import StaffUser

	if not isinstance(user, StaffUser) or application is None:
		return False
	if staff_is_case_manager(user):
		return True
	if staff_requires_case_isolation(user):
		return staff_is_primary_assignee(user, application.id)
	return False


def staff_can_access_task(user: Any, task: Any) -> bool:
	"""
	Non-managers: only own tasks.
	Line staff: also only when they currently own the case (Overview assignee).
	"""
	from core.models import StaffUser

	if not isinstance(user, StaffUser) or task is None:
		return False
	if staff_is_case_manager(user):
		return True
	if task.assigned_staff_id is None or int(task.assigned_staff_id) != int(user.id):
		return False
	if staff_requires_case_isolation(user):
		application_id = getattr(task, "application_id", None)
		if application_id is None and getattr(task, "application", None) is not None:
			application_id = getattr(task.application, "id", None)
		if application_id is None:
			return False
		return staff_is_primary_assignee(user, int(application_id))
	return True


def filter_applications_for_staff(queryset: QuerySet, staff_user: Any) -> QuerySet:
	"""Line staff only see applications they currently own."""
	if staff_is_case_manager(staff_user):
		return queryset
	if staff_requires_case_isolation(staff_user):
		return queryset.annotate(
			primary_assignee_id=_primary_assignee_subquery(application_fk="pk"),
		).filter(primary_assignee_id=staff_user.id)
	return queryset.none()


def filter_tasks_for_staff_case_owner(queryset: QuerySet, staff_user: Any) -> QuerySet:
	"""
	My Cases / task list for line staff:
	- task assigned to them, AND
	- they are the current primary owner of that case
	"""
	return (
		queryset.filter(assigned_staff_id=staff_user.id)
		.annotate(primary_assignee_id=_primary_assignee_subquery(application_fk="application_id"))
		.filter(primary_assignee_id=staff_user.id)
	)


def assigned_application_ids_for_staff(staff_user: Any) -> QuerySet:
	"""Application ids currently owned by this staffer (primary assignee)."""
	from core.models import Application

	return (
		Application.objects.annotate(
			primary_assignee_id=_primary_assignee_subquery(application_fk="pk"),
		)
		.filter(primary_assignee_id=staff_user.id)
		.values_list("id", flat=True)
	)
