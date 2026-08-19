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


def staff_has_closed_task_on_application(staff_user: Any, application_id: int) -> bool:
	"""True when this staffer personally completed work on the case."""
	from core.models import Task

	return Task.objects.filter(
		application_id=application_id,
		assigned_staff_id=staff_user.id,
		status="completed",
	).exclude(completion_notes__icontains="Replaced by a newer").exclude(completion_notes__icontains="Superseded").exists()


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
		return staff_is_primary_assignee(user, application.id) or staff_has_closed_task_on_application(
			user, application.id
		)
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
		task_state = (getattr(task, "status", "") or "").strip().lower()
		if task_state == "completed":
			if int(getattr(task, "assigned_staff_id", 0) or 0) != int(user.id):
				return False
			notes = (getattr(task, "completion_notes", "") or "").lower()
			return "superseded" not in notes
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
	- open tasks: assigned to them AND they are the current primary owner of that case
	- completed/cancelled tasks: always include their own finished work (even if admin
	  completed the step or case ownership moved to someone else)
	"""
	owned_open = (
		queryset.filter(
			assigned_staff_id=staff_user.id,
			status__in=list(OPEN_TASK_STATUSES),
		)
		.annotate(primary_assignee_id=_primary_assignee_subquery(application_fk="application_id"))
		.filter(primary_assignee_id=staff_user.id)
	)
	own_closed = queryset.filter(
		assigned_staff_id=staff_user.id,
		status="completed",
	).exclude(completion_notes__icontains="Replaced by a newer").exclude(completion_notes__icontains="Superseded")
	return owned_open | own_closed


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


# Pipeline stages that require a named workload task before line staff can advance.
STAGE_TASK_TYPES: dict[str, tuple[str, ...]] = {
	"ASSESSMENT_PENDING": ("document_review", "audit"),
	"FORM_FILLING": ("form_filling",),
	"REVIEW_PENDING": ("form_review",),
	"READY_FOR_SUBMISSION": ("submission",),
	"SUBMITTED": ("delivery_follow_up",),
}

ALLOWED_LINE_STAFF_TRANSITIONS: dict[str, frozenset[str]] = {
	"ASSESSMENT_PENDING": frozenset(
		{"ASSESSMENT_COMPLETED", "DOCUMENTS_REQUIRED", "DOCUMENT_UPLOAD_PENDING", "PAYMENT_PENDING"}
	),
	"FORM_FILLING": frozenset({"REVIEW_PENDING"}),
	"REVIEW_PENDING": frozenset({"READY_FOR_SUBMISSION", "FORM_FILLING"}),
	"READY_FOR_SUBMISSION": frozenset({"SUBMITTED"}),
	"SUBMITTED": frozenset({"DELIVERED"}),
}


def get_newest_open_task(application_id: int):
	from core.models import Task

	return (
		Task.objects.filter(
			application_id=application_id,
			status__in=list(OPEN_TASK_STATUSES),
		)
		.select_related("assigned_staff")
		.order_by("-updated_at", "-id")
		.first()
	)


def resolve_application_kanban_stage(application: Any) -> str:
	"""Resolved kanban stage (matches admin UI), not only the persisted column."""
	from core.views import ApplicationListCreateAPIView

	return ApplicationListCreateAPIView.resolve_kanban_stage_for_app(application)


def get_open_task_for_kanban_stage(application_id: int, kanban_stage: str | None):
	from core.models import Task

	kanban = (kanban_stage or "").strip().upper()
	task_types = STAGE_TASK_TYPES.get(kanban)
	if not task_types:
		return None
	return (
		Task.objects.filter(
			application_id=application_id,
			task_type__in=task_types,
			status__in=list(OPEN_TASK_STATUSES),
		)
		.select_related("assigned_staff")
		.order_by("-updated_at", "-id")
		.first()
	)


def staff_can_advance_kanban_stage(
	user: Any,
	application: Any,
	*,
	from_stage: str,
	to_stage: str,
) -> tuple[bool, str]:
	"""
	Line staff may only complete the current assigned step, and only to the next
	allowed stage. Admin / ops can always move the case.
	"""
	if staff_is_case_manager(user):
		return True, ""
	if not staff_requires_case_isolation(user):
		return True, ""

	current = (from_stage or "").strip().upper()
	target = (to_stage or "").strip().upper()
	if current == target or not target:
		return True, ""

	allowed = ALLOWED_LINE_STAFF_TRANSITIONS.get(current)
	if not allowed or target not in allowed:
		return False, "Only admin or ops can move the case to that stage."

	task = get_open_task_for_kanban_stage(getattr(application, "id", None), current)
	if task is None:
		return False, "This step has no assigned task yet. Ask admin or ops to assign it first."
	if not task.assigned_staff_id:
		return False, "This step is unassigned. Ask admin or ops to assign it first."
	if int(task.assigned_staff_id) != int(user.id):
		assignee = getattr(task, "assigned_staff", None)
		name = (
			(getattr(assignee, "full_name", None) or getattr(assignee, "username", None) or "another staff member")
			if assignee
			else "another staff member"
		)
		return False, f"This step is assigned to {name}."
	return True, ""
