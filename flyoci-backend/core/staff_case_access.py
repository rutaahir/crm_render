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


STAFF_STAGE_COMPLETED = "staff_stage_completed"
STAFF_STAGE_ADVANCED = "staff_stage_advanced"


def _normalize_kanban_stage(value: str | None) -> str:
	return str(value or "").strip().upper().replace(" ", "_")


def _is_work_stage_resting(logs: list, work_stage: str) -> bool:
	work_stage = _normalize_kanban_stage(work_stage)
	for log in reversed(logs or []):
		if not isinstance(log, dict):
			continue
		action = str(log.get("action") or "")
		metadata = log.get("metadata") or {}
		if not isinstance(metadata, dict):
			metadata = {}
		if (
			action in (STAFF_STAGE_ADVANCED, "staff_stage_auto_advanced")
			and _normalize_kanban_stage(metadata.get("from_stage")) == work_stage
		):
			return False
		if (
			action == STAFF_STAGE_COMPLETED
			and _normalize_kanban_stage(metadata.get("stage")) == work_stage
		):
			return True
	return False


def is_staff_kanban_step_resting(application: Any, kanban_stage: str | None = None) -> bool:
	"""True when staff marked the current pipeline step complete (matches slide-over UI)."""
	kanban = _normalize_kanban_stage(kanban_stage or resolve_application_kanban_stage(application))
	if kanban == "ASSESSMENT_COMPLETED":
		return True
	if kanban in STAGE_TASK_TYPES:
		logs = getattr(application, "audit_logs", None) or []
		return _is_work_stage_resting(logs, kanban)
	return False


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


# Kept for callers that still import this map (e.g. assessment resting column).
STAFF_ALLOWED_COMPLETE_MOVES: dict[str, str] = {
	"ASSESSMENT_PENDING": "ASSESSMENT_COMPLETED",
}


def _assignee_display_name(task: Any) -> str:
	assignee = getattr(task, "assigned_staff", None)
	if not assignee:
		return "another staff member"
	return (
		getattr(assignee, "full_name", None)
		or getattr(assignee, "username", None)
		or "another staff member"
	)


def staff_owns_open_stage_task(
	user: Any,
	application: Any,
	*,
	stage: str,
) -> tuple[bool, str]:
	"""
	True when line staff may act on this pipeline stage.

	- Admin / ops: always
	- No open task / unassigned task: allowed (staff can claim by acting)
	- Task assigned to someone else: blocked
	- Task assigned to this staff: allowed
	"""
	if staff_is_case_manager(user):
		return True, ""
	if not staff_requires_case_isolation(user):
		return True, ""

	kanban = _normalize_kanban_stage(stage)
	application_id = getattr(application, "id", None)
	task = get_open_task_for_kanban_stage(application_id, kanban) or get_newest_open_task(application_id)
	if task is None:
		return True, ""
	if not task.assigned_staff_id:
		return True, ""
	if int(task.assigned_staff_id) != int(user.id):
		return False, f"This step is assigned to {_assignee_display_name(task)}."
	return True, ""


def staff_can_mark_stage_completed(
	user: Any,
	application: Any,
	*,
	stage: str,
) -> tuple[bool, str]:
	"""Line staff may update status unless the step is assigned to someone else."""
	return staff_owns_open_stage_task(user, application, stage=stage)


def staff_can_advance_kanban_stage(
	user: Any,
	application: Any,
	*,
	from_stage: str,
	to_stage: str,
) -> tuple[bool, str]:
	"""
	Admin / ops can move the case to any stage.

	Line staff may move/update unless the current step is assigned to another staffer.
	Unassigned steps are allowed — no admin assignment required first.
	"""
	if staff_is_case_manager(user):
		return True, ""
	if not staff_requires_case_isolation(user):
		return True, ""

	current = _normalize_kanban_stage(from_stage)
	target = _normalize_kanban_stage(to_stage)
	if not target:
		return True, ""

	check_stage = current or target
	return staff_owns_open_stage_task(user, application, stage=check_stage)
