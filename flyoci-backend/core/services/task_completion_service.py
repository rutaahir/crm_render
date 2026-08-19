"""
Auto-complete workload tasks when staff finish case actions (audit, stage moves),
and create the next staff-owned task for Review Pending / Ready for Submission.
"""
from __future__ import annotations

import logging
from datetime import timedelta

from core.models import Application, Document, StaffUser, Task
from core.services.task_notification_service import notify_admins_task_status_change
from django.db.models import Q, QuerySet
from django.utils import timezone

logger = logging.getLogger(__name__)

PENDING_TASK_STATUSES = ["new", "in_progress", "blocked"]


def exclude_replaced_duplicate_tasks(queryset: QuerySet) -> QuerySet:
    """Hide old duplicate review tasks closed when a newer task was created for the same case."""
    return queryset.exclude(
        Q(completion_notes__icontains="Superseded")
        | Q(completion_notes__icontains="Replaced by a newer")
    )


TERMINAL_STAGES = {"closed", "decision_received"}
TERMINAL_STATUSES = {"completed", "approved", "rejected", "dispatched"}
TERMINAL_KANBAN = {"DELIVERED"}
KANBAN_PROGRESSION = [
    "NEW_LEAD",
    "ASSESSMENT_PENDING",
    "ASSESSMENT_COMPLETED",
    "DOCUMENTS_REQUIRED",
    "PAYMENT_PENDING",
    "DOCUMENT_UPLOAD_PENDING",
    "FORM_FILLING",
    "REVIEW_PENDING",
    "READY_FOR_SUBMISSION",
    "SUBMITTED",
    "DELIVERED",
]


def _normalized_app_state(application: Application) -> dict[str, str]:
    return {
        "stage": (application.current_stage or "").strip().lower(),
        "status": (application.application_status or "").strip().lower(),
        "kanban": (application.kanban_stage or "").strip().upper(),
    }


def _kanban_at_or_past(kanban: str, threshold: str) -> bool:
    normalized = (kanban or "").strip().upper()
    target = (threshold or "").strip().upper()
    # Legacy column aliases.
    if normalized == "PASSPORT_QUOTE_PENDING":
        normalized = "PAYMENT_PENDING"
    if target == "PASSPORT_QUOTE_PENDING":
        target = "PAYMENT_PENDING"
    if normalized == "AUDIT_PENDING":
        normalized = "ASSESSMENT_PENDING"
    if target == "AUDIT_PENDING":
        target = "ASSESSMENT_PENDING"
    if normalized == "AUDIT_COMPLETED":
        normalized = "ASSESSMENT_COMPLETED"
    if target == "AUDIT_COMPLETED":
        target = "ASSESSMENT_COMPLETED"
    if not normalized or not target:
        return False
    try:
        return KANBAN_PROGRESSION.index(normalized) >= KANBAN_PROGRESSION.index(target)
    except ValueError:
        return False


def _is_apostille_case(application: Application) -> bool:
    try:
        from core.apostille_support import is_apostille_application

        return is_apostille_application(application)
    except Exception:
        return (getattr(application, "case_type", "") or "").strip().lower() == "apostille"


def _apostille_needs_active_work(application: Application) -> bool:
    state = _normalized_app_state(application)
    stage = state["stage"]
    status = state["status"]
    if stage == "initial_review" and status in {"under_review", "draft"}:
        return True
    if stage == "correction_requested" or status in {"rejected", "correction_requested"}:
        return True
    if status == "under_review":
        return True
    return False


def is_case_terminal(application: Application) -> bool:
    state = _normalized_app_state(application)
    if _is_apostille_case(application):
        return state["stage"] in {"closed"} or state["status"] in {"completed", "dispatched"}
    return (
        state["stage"] in TERMINAL_STAGES
        or state["status"] in TERMINAL_STATUSES
        or state["kanban"] in TERMINAL_KANBAN
    )


def is_open_task_obsolete(task: Task, application: Application | None = None) -> bool:
    """Return True when an open task's work was already finished on the case."""
    app = application or getattr(task, "application", None)
    if not app:
        return False

    status = (task.status or "").strip().lower()
    if status not in PENDING_TASK_STATUSES:
        return False

    if is_case_terminal(app):
        return True

    state = _normalized_app_state(app)
    stage = state["stage"]
    app_status = state["status"]
    kanban = state["kanban"]
    task_type = (task.task_type or "").strip().lower()

    if task_type in {"document_review", "audit"}:
        if _is_apostille_case(app):
            if _apostille_needs_active_work(app):
                return False
            if stage in {"payment_pending", "final_submission_pending", "in_preparation", "closed"}:
                return True
            if app_status in {"approved", "payment_pending", "processing", "completed", "dispatched"}:
                return True
            return False

        if stage in {"payment_pending", "correction_requested"} or app_status == "correction_requested":
            return True
        if stage in {"in_preparation", "submitted", "decision_received", "closed"}:
            return True
        if _kanban_at_or_past(kanban, "REVIEW_PENDING"):
            return True

    if task_type == "form_filling":
        # Form filling is not active work while waiting for customer documents.
        if kanban == "DOCUMENT_UPLOAD_PENDING" or stage in {"paid", "payment_pending"}:
            return True
        try:
            from core.models import Document

            has_docs = (
                Document.objects.filter(application_id=app.id)
                .exclude(file_path__isnull=True)
                .exclude(file_path="")
                .exists()
            )
            if not has_docs:
                return True
        except Exception:
            pass
        if _kanban_at_or_past(kanban, "REVIEW_PENDING") or stage == "submitted":
            return True

    if task_type == "other":
        # Await-docs tasks finish once documents land or case moves past upload pending.
        description = (getattr(task, "description", "") or "").lower()
        if "[auto_task:payment-await-docs:" in description:
            try:
                from core.models import Document

                has_docs = (
                    Document.objects.filter(application_id=app.id)
                    .exclude(file_path__isnull=True)
                    .exclude(file_path="")
                    .exists()
                )
                if has_docs or kanban not in {"", "DOCUMENT_UPLOAD_PENDING", "PAYMENT_PENDING"}:
                    return True
            except Exception:
                if kanban not in {"", "DOCUMENT_UPLOAD_PENDING", "PAYMENT_PENDING"}:
                    return True

    if task_type == "form_review":
        if _kanban_at_or_past(kanban, "READY_FOR_SUBMISSION") or stage == "submitted":
            return True

    if task_type == "submission":
        if kanban == "SUBMITTED" or stage == "submitted":
            return True

    if task_type == "delivery_follow_up":
        if _is_apostille_case(app):
            return stage in {"closed"} or app_status in {"completed", "dispatched"}
        return (
            stage in {"decision_received", "closed"}
            or app_status in {"completed", "approved", "rejected", "dispatched"}
            or _kanban_at_or_past(kanban, "DELIVERED")
        )

    if task_type == "other":
        if _is_apostille_case(app):
            return stage in {"closed"} or app_status in {"completed", "dispatched"}
        if stage in {"submitted", "decision_received", "closed"}:
            return True
        if _kanban_at_or_past(kanban, "SUBMITTED"):
            return True

    return False


def resolve_task_effective_status(task: Task, application: Application | None = None) -> str:
    status = (task.status or "").strip().lower()
    if status in {"completed", "cancelled"}:
        return status
    if is_open_task_obsolete(task, application):
        return "completed"
    return status or "new"


def ensure_apostille_open_review_tasks() -> int:
    """Backfill open document-review tasks for apostille cases that still need staff action."""
    from core.services.review_task_service import ensure_document_review_task, resolve_upload_round

    created = 0
    queryset = Application.objects.filter(case_type="apostille").only(
        "id",
        "current_stage",
        "application_status",
        "updated_at",
        "application_date",
        "correction_requested_at",
        "correction_resubmitted_at",
    )
    for app in queryset:
        if not _apostille_needs_active_work(app):
            continue
        has_open = Task.objects.filter(
            application_id=app.id,
            task_type="document_review",
            status__in=PENDING_TASK_STATUSES,
        ).exists()
        if has_open:
            continue
        is_reupload = (app.current_stage or "").strip().lower() == "correction_requested" or (
            app.application_status or ""
        ).strip().lower() in {"rejected", "correction_requested"}
        round_key = resolve_upload_round(app, is_reupload=is_reupload)
        task = ensure_document_review_task(app.id, upload_round=round_key, is_reupload=is_reupload)
        if task:
            created += 1
    return created


def sync_obsolete_open_tasks(*, tasks: list[Task] | None = None, actor: StaffUser | None = None) -> int:
    """Persist completion only for open tasks that are individually obsolete."""
    if not tasks:
        return 0

    now_ts = timezone.now()
    synced = 0
    for task in tasks:
        app = getattr(task, "application", None)
        if not app:
            continue
        status = (task.status or "").strip().lower()
        if status not in PENDING_TASK_STATUSES:
            continue
        if not is_open_task_obsolete(task, app):
            continue

        previous_status = task.status
        notes = (task.completion_notes or "").strip()
        reason = "Auto-completed: case work already finished."
        task.completion_notes = f"{notes}\n{reason}".strip() if notes else reason
        task.status = "completed"
        task.completed_at = now_ts
        task.updated_at = now_ts
        if actor:
            task.completed_by = actor
        task.save(
            update_fields=["completion_notes", "status", "completed_at", "updated_at", "completed_by"]
        )
        notify_admins_task_status_change(
            task,
            previous_status=previous_status,
            new_status="completed",
            actor=actor,
        )
        try:
            from core.services.admin_pending_action_reminder_service import resolve_task_action_alerts

            resolve_task_action_alerts(task)
        except Exception:
            pass
        synced += 1
    return synced


def complete_pending_tasks(
    application: Application,
    *,
    reason: str,
    task_types: list[str] | None = None,
    actor: StaffUser | None = None,
) -> int:
    """Mark matching open tasks completed for one application."""
    queryset = Task.objects.filter(
        application=application,
        status__in=PENDING_TASK_STATUSES,
    ).select_related("assigned_staff", "application")
    if task_types:
        queryset = queryset.filter(task_type__in=task_types)

    now_ts = timezone.now()
    completed_count = 0
    for task in queryset:
        previous_status = task.status
        notes = (task.completion_notes or "").strip()
        task.completion_notes = f"{notes}\n{reason}".strip() if notes else reason
        task.status = "completed"
        task.completed_at = now_ts
        task.updated_at = now_ts
        if actor:
            task.completed_by = actor
        task.save(
            update_fields=["completion_notes", "status", "completed_at", "updated_at", "completed_by"]
        )
        notify_admins_task_status_change(
            task,
            previous_status=previous_status,
            new_status="completed",
            actor=actor,
        )
        try:
            from core.services.admin_pending_action_reminder_service import resolve_task_action_alerts

            resolve_task_action_alerts(task)
        except Exception:
            pass
        completed_count += 1
    return completed_count


def auto_complete_tasks_after_audit(application: Application, *, actor: StaffUser | None = None) -> int:
    """Document review / audit tasks finish when audit result is saved."""
    return complete_pending_tasks(
        application,
        reason="Auto-completed: audit review submitted.",
        task_types=["document_review", "audit"],
        actor=actor,
    )


def auto_complete_tasks_for_stage(
    application: Application,
    *,
    stage_after: str,
    status_after: str,
    kanban_stage: str | None = None,
    actor: StaffUser | None = None,
) -> int:
    """Complete workload tasks when kanban/backend stage advances."""
    stage = (stage_after or "").strip().lower()
    status = (status_after or "").strip().lower()
    kanban = (kanban_stage or "").strip().upper()
    total = 0

    if stage in {"payment_pending", "correction_requested"} or status == "correction_requested":
        total += complete_pending_tasks(
            application,
            reason="Auto-completed: document review finished.",
            task_types=["document_review", "audit"],
            actor=actor,
        )

    if kanban == "REVIEW_PENDING":
        total += complete_pending_tasks(
            application,
            reason="Auto-completed: form filling finished, sent to review.",
            task_types=["form_filling"],
            actor=actor,
        )

    if kanban in {"READY_FOR_SUBMISSION", "FORM_FILLING"}:
        total += complete_pending_tasks(
            application,
            reason="Auto-completed: form review finished.",
            task_types=["form_review"],
            actor=actor,
        )

    if kanban == "READY_FOR_SUBMISSION":
        total += complete_pending_tasks(
            application,
            reason="Auto-completed: case ready for submission.",
            task_types=["form_filling"],
            actor=actor,
        )

    if stage == "submitted" or kanban == "SUBMITTED":
        total += complete_pending_tasks(
            application,
            reason="Auto-completed: application submitted.",
            task_types=["form_filling", "form_review", "submission"],
            actor=actor,
        )

    if (
        stage in {"closed", "decision_received"}
        or status in {"completed", "approved", "rejected"}
        or kanban == "DELIVERED"
    ):
        total += complete_pending_tasks(
            application,
            reason="Auto-completed: case reached final stage.",
            actor=actor,
        )

    return total


def _ensure_open_form_filling_task(application: Application, *, actor: StaffUser | None = None) -> Task | None:
    """Recreate form filling when a case is sent back, if none is already open."""
    existing = (
        Task.objects.filter(
            application=application,
            task_type="form_filling",
            status__in=PENDING_TASK_STATUSES,
        )
        .order_by("-id")
        .first()
    )
    if existing:
        return existing

    has_documents = (
        Document.objects.filter(application=application)
        .exclude(file_path__isnull=True)
        .exclude(file_path="")
        .exists()
    )
    if not has_documents:
        return None

    has_open_review = Task.objects.filter(
        application=application,
        task_type__in=["document_review", "audit"],
        status__in=PENDING_TASK_STATUSES,
    ).exists()
    if has_open_review:
        return None

    from core.services.task_notification_service import notify_staff_task_assigned
    from core.services.task_routing_service import resolve_assignee_for_application, resolve_routed_staff

    now_ts = timezone.now()
    deadline = now_ts + timedelta(hours=24)
    deadline_label = timezone.localtime(deadline).strftime("%Y-%m-%d %H:%M")
    marker = f"[auto_task:form-filling-return:{application.id}:{int(now_ts.timestamp())}]"
    routed = resolve_routed_staff(application, task_type="form_filling")
    assignee = resolve_assignee_for_application(
        application,
        task_type="form_filling",
        roles=["case_processor", "reviewer", "ops_manager"],
    )
    assignment_source = "routing" if routed and assignee and routed.id == assignee.id else "auto"
    description = (
        f"{marker} Case {application.reference_number}: Form filling required "
        f"(returned from review). Deadline: {deadline_label}."
    )
    task = Task.objects.create(
        application=application,
        assigned_staff=assignee,
        created_by=application.user,
        task_type="form_filling",
        description=description,
        status="new",
        priority="high",
        deadline=deadline,
        sla_hours=24,
    )
    if assignee:
        notify_staff_task_assigned(task, assignment_source=assignment_source, staff=assignee)
    return task


def _ensure_open_delivery_follow_up_task(application: Application, *, actor: StaffUser | None = None) -> Task | None:
    """Create delivery follow-up when a case is marked submitted, if none is already open."""
    existing = (
        Task.objects.filter(
            application=application,
            task_type="delivery_follow_up",
            status__in=PENDING_TASK_STATUSES,
        )
        .order_by("-id")
        .first()
    )
    if existing:
        return existing

    from core.services.task_notification_service import notify_staff_task_assigned
    from core.services.task_routing_service import resolve_assignee_for_application, resolve_routed_staff

    now_ts = timezone.now()
    sla_hours = 72
    deadline = now_ts + timedelta(hours=sla_hours)
    deadline_label = timezone.localtime(deadline).strftime("%Y-%m-%d %H:%M")
    marker = f"[auto_task:delivery-follow-up:{application.id}:{int(now_ts.timestamp())}]"
    routed = resolve_routed_staff(application, task_type="delivery_follow_up")
    assignee = resolve_assignee_for_application(
        application,
        task_type="delivery_follow_up",
        roles=["case_processor", "reviewer", "ops_manager"],
    )
    assignment_source = "routing" if routed and assignee and routed.id == assignee.id else "auto"
    description = (
        f"{marker} Case {application.reference_number}: Monitor government decision and update "
        f"the result. Deadline: {deadline_label}."
    )
    task = Task.objects.create(
        application=application,
        assigned_staff=assignee,
        created_by=application.user,
        task_type="delivery_follow_up",
        description=description,
        status="new",
        priority="medium",
        deadline=deadline,
        sla_hours=sla_hours,
    )
    if assignee:
        notify_staff_task_assigned(task, assignment_source=assignment_source, staff=assignee)
    return task


def ensure_follow_on_tasks_for_stage(
    application: Application,
    *,
    kanban_stage: str | None = None,
    actor: StaffUser | None = None,
) -> None:
    """Create the next staff-owned workload task after a pipeline stage move."""
    kanban = (kanban_stage or getattr(application, "kanban_stage", "") or "").strip().upper()
    if kanban == "REVIEW_PENDING":
        from core.services.form_review_task_service import ensure_form_review_task

        ensure_form_review_task(application.id, submitted_by=actor)
    elif kanban == "READY_FOR_SUBMISSION":
        from core.services.submission_task_service import ensure_submission_task

        ensure_submission_task(application.id, approved_by=actor)
    elif kanban == "FORM_FILLING":
        _ensure_open_form_filling_task(application, actor=actor)
    elif kanban == "SUBMITTED":
        _ensure_open_delivery_follow_up_task(application, actor=actor)


def sync_workload_tasks_for_stage(
    application: Application,
    *,
    stage_after: str,
    status_after: str,
    kanban_stage: str | None = None,
    actor: StaffUser | None = None,
) -> int:
    """Close tasks for the stage that just finished, then open the next owned task."""
    completed = auto_complete_tasks_for_stage(
        application,
        stage_after=stage_after,
        status_after=status_after,
        kanban_stage=kanban_stage,
        actor=actor,
    )
    try:
        ensure_follow_on_tasks_for_stage(application, kanban_stage=kanban_stage, actor=actor)
    except Exception:
        logger.exception(
            "ensure_follow_on_tasks_for_stage failed for application %s",
            getattr(application, "id", None),
        )
    return completed
