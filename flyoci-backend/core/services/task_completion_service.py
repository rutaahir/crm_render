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


_OPEN_TASK_STATUSES = frozenset({"new", "in_progress", "blocked"})
_OPEN_TASK_TYPE_RANK = {
    "document_review": 0,
    "audit": 0,
    "form_filling": 1,
    "form_review": 2,
    "submission": 3,
    "delivery_follow_up": 4,
    "other": 40,
}


def collapse_tasks_one_per_case(tasks: list[Task], staff_id: int | None = None) -> list[Task]:
    """
    Staff My Cases: up to two rows per case —
    the current open task (if any) plus one credited completion (if any).

    Previously skipped completions whenever open work existed, which hid finished
    Assessment work while a Payment pending hold task was still open.
    """
    open_by_case: dict[int | str, list[Task]] = {}
    done_by_case: dict[int | str, list[Task]] = {}

    for task in tasks:
        status = (getattr(task, "status", "") or "").strip().lower()
        app_id = getattr(task, "application_id", None)
        key: int | str = int(app_id) if app_id else f"task:{getattr(task, 'id', 0)}"
        if status in _OPEN_TASK_STATUSES:
            open_by_case.setdefault(key, []).append(task)
            continue
        if status != "completed":
            continue
        completed_by = getattr(task, "completed_by_id", None)
        if not completed_by:
            continue
        done_by_case.setdefault(key, []).append(task)

    def _open_rank(task: Task) -> tuple:
        status = (getattr(task, "status", "") or "").strip().lower()
        task_type = (getattr(task, "task_type", "") or "").strip().lower()
        blocked = 1 if status == "blocked" else 0
        return (blocked, _OPEN_TASK_TYPE_RANK.get(task_type, 10), -(getattr(task, "id", 0) or 0))

    def _done_rank(task: Task) -> tuple:
        completed_by = getattr(task, "completed_by_id", None) or 0
        mine = 0 if staff_id and int(completed_by) == int(staff_id) else 1
        completed_at = getattr(task, "completed_at", None)
        ts = completed_at.timestamp() if completed_at else 0
        return (mine, -ts, -(getattr(task, "id", 0) or 0))

    rows: list[Task] = []
    for key, bucket in open_by_case.items():
        rows.append(sorted(bucket, key=_open_rank)[0])
    for key, bucket in done_by_case.items():
        rows.append(sorted(bucket, key=_done_rank)[0])
    return rows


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
        description = (getattr(task, "description", "") or "").lower()
        if "[auto_task:assessment-await-payment:" in description:
            paid = bool(getattr(app, "payment_confirmed", False)) or (
                (getattr(app, "full_payment_status", "") or "").strip().lower() == "paid"
            ) or app_status == "paid"
            return paid
        # Await-docs tasks finish once documents land or case moves past upload pending.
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


def _staff_who_completed_assessment(application: Application) -> StaffUser | None:
    """Staff who actually submitted the assessment / credited document review."""
    credited = (
        Task.objects.filter(
            application=application,
            task_type__in=["document_review", "audit"],
            status="completed",
            completed_by__isnull=False,
        )
        .select_related("completed_by")
        .order_by("-completed_at", "-id")
    )
    for task in credited:
        description = (task.description or "").lower()
        if "audit-submitted" in description or (task.task_type or "").strip().lower() == "audit":
            if task.completed_by and task.completed_by.is_active:
                return task.completed_by
    for task in credited:
        if task.completed_by and task.completed_by.is_active:
            return task.completed_by
    return None


def credit_auto_closed_reviews_to_assessment_staff(*, limit: int = 200) -> int:
    """Leftover document-review rows closed after assessment should credit the assessor."""
    tasks = (
        Task.objects.filter(
            task_type="document_review",
            status="completed",
            completed_by__isnull=True,
            completion_notes__icontains="auto-completed",
        )
        .select_related("application", "application__service")
        .order_by("-updated_at")[:limit]
    )
    updated = 0
    for task in tasks:
        app = getattr(task, "application", None)
        if not app:
            continue
        staff = _staff_who_completed_assessment(app)
        if not staff:
            continue
        task.completed_by = staff
        notes = (task.completion_notes or "").strip()
        if "Completed: assessment submitted." not in notes:
            task.completion_notes = "Completed: assessment submitted."
        task.save(update_fields=["completed_by", "completion_notes", "updated_at"])
        updated += 1
    return updated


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
        closer = actor
        task_type = (task.task_type or "").strip().lower()
        if task_type in {"document_review", "audit"}:
            closer = actor or _staff_who_completed_assessment(app)
            reason = "Completed: assessment submitted." if closer else "Auto-completed: case work already finished."
        else:
            reason = "Auto-completed: case work already finished."
        notes = (task.completion_notes or "").strip()
        task.completion_notes = f"{notes}\n{reason}".strip() if notes else reason
        task.status = "completed"
        task.completed_at = now_ts
        task.updated_at = now_ts
        if closer:
            task.completed_by = closer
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
    reason = (
        "Completed: assessment submitted."
        if actor
        else "Auto-completed: audit review submitted."
    )
    return complete_pending_tasks(
        application,
        reason=reason,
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
            reason="Completed: document review finished." if actor else "Auto-completed: document review finished.",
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


def _application_awaiting_service_payment(application: Application) -> bool:
    if bool(getattr(application, "payment_confirmed", False)):
        return False
    if (getattr(application, "full_payment_status", "") or "").strip().lower() == "paid":
        return False
    if (application.application_status or "").strip().lower() == "paid":
        return False
    audit_result = (getattr(application, "audit_result", "") or "").strip().lower()
    stage = (application.current_stage or "").strip().lower()
    status = (application.application_status or "").strip().lower()
    kanban = (application.kanban_stage or "").strip().upper()
    return (
        audit_result == "green"
        or stage == "payment_pending"
        or status == "payment_pending"
        or kanban in {"PAYMENT_PENDING", "ASSESSMENT_COMPLETED"}
    )


def ensure_payment_pending_wait_task(application: Application, *, actor: StaffUser | None = None) -> Task | None:
    """Keep the case on Workload / My Cases while waiting for the customer to pay."""
    if not _application_awaiting_service_payment(application):
        return None

    existing = (
        Task.objects.filter(
            application=application,
            status__in=PENDING_TASK_STATUSES,
            description__icontains="[auto_task:assessment-await-payment:",
        )
        .order_by("-id")
        .first()
    )
    if existing:
        if (existing.status or "").strip().lower() != "blocked":
            existing.status = "blocked"
            existing.save(update_fields=["status", "updated_at"])
        return existing

    from core.services.task_routing_service import resolve_assignee_for_application

    last_owned = (
        Task.objects.filter(application=application, assigned_staff__isnull=False)
        .select_related("assigned_staff")
        .order_by("-updated_at", "-id")
        .first()
    )
    assignee = None
    if last_owned and last_owned.assigned_staff and last_owned.assigned_staff.is_active:
        from core.services.task_assignment_service import staff_can_own_cases

        if staff_can_own_cases(last_owned.assigned_staff):
            assignee = last_owned.assigned_staff
    if not assignee:
        assignee = resolve_assignee_for_application(
            application,
            task_type="other",
            roles=["case_processor", "reviewer", "ops_manager"],
        )

    now_ts = timezone.now()
    deadline = now_ts + timedelta(hours=72)
    deadline_label = timezone.localtime(deadline).strftime("%Y-%m-%d %H:%M")
    marker = f"[auto_task:assessment-await-payment:{application.id}]"
    description = (
        f"{marker} Case {application.reference_number}: Assessment complete. "
        "Waiting for the customer to pay the service fee. "
        f"Deadline: {deadline_label}."
    )
    return Task.objects.create(
        application=application,
        assigned_staff=assignee,
        created_by=application.user,
        task_type="other",
        description=description,
        status="blocked",
        priority="high",
        deadline=deadline,
        sla_hours=72,
    )


def backfill_payment_pending_wait_tasks(*, limit: int = 200) -> int:
    queryset = (
        Application.objects.filter(
            Q(kanban_stage__iexact="PAYMENT_PENDING")
            | Q(current_stage="payment_pending")
            | Q(application_status="payment_pending")
        )
        .exclude(Q(payment_confirmed=True) | Q(full_payment_status="paid") | Q(application_status="paid"))
        .order_by("-updated_at")[:limit]
    )
    created = 0
    for application in queryset:
        before = Task.objects.filter(
            application=application,
            status__in=PENDING_TASK_STATUSES,
            description__icontains="[auto_task:assessment-await-payment:",
        ).exists()
        task = ensure_payment_pending_wait_task(application)
        if task and not before:
            created += 1
    return created


def backfill_form_filling_after_payment(*, limit: int = 200) -> int:
    """Create a Form Filling task when payment is done, docs exist, and assessment is finished."""
    queryset = (
        Application.objects.filter(
            Q(payment_confirmed=True) | Q(full_payment_status="paid") | Q(application_status="paid")
        )
        .exclude(current_stage__in=["submitted", "decision_received", "closed"])
        .exclude(application_status__in=["completed", "submitted", "dispatched", "rejected"])
        .order_by("-updated_at")[:limit]
    )
    created = 0
    for application in queryset:
        kanban = (getattr(application, "kanban_stage", "") or "").strip().upper()
        if kanban in {"READY_FOR_SUBMISSION", "SUBMITTED", "DELIVERED"}:
            continue
        if Task.objects.filter(
            application=application,
            task_type="form_filling",
            status__in=PENDING_TASK_STATUSES,
        ).exists():
            continue
        if Task.objects.filter(application=application, task_type="form_filling").exclude(status="cancelled").exists():
            continue
        has_docs = (
            Document.objects.filter(application=application)
            .exclude(file_path__isnull=True)
            .exclude(file_path="")
            .exists()
        )
        if not has_docs:
            continue
        assessment_done = (getattr(application, "audit_result", "") or "").strip().lower() == "green" or bool(
            getattr(application, "audit_skipped", False)
        )
        audit_fee = int(getattr(application, "audit_fee_pence", 0) or 0)
        if audit_fee > 0 and not assessment_done:
            continue
        task = _ensure_open_form_filling_task(application)
        if task:
            created += 1
            if kanban in {"", "DOCUMENT_UPLOAD_PENDING", "PAYMENT_PENDING", "NEW_LEAD", "ASSESSMENT_COMPLETED"}:
                application.kanban_stage = "FORM_FILLING"
                application.save(update_fields=["kanban_stage", "updated_at"])
    return created


def _ensure_open_form_filling_task(application: Application, *, actor: StaffUser | None = None) -> Task | None:
    """Create form filling when payment is done and documents are ready."""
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
    assessment_done = (getattr(application, "audit_result", "") or "").strip().lower() == "green" or bool(
        getattr(application, "audit_skipped", False)
    )
    if has_open_review and assessment_done:
        complete_pending_tasks(
            application,
            reason="Completed: assessment submitted.",
            task_types=["document_review", "audit"],
            actor=actor or _staff_who_completed_assessment(application),
        )
        has_open_review = False
    if has_open_review:
        return None

    from core.services.task_notification_service import notify_staff_task_assigned
    from core.services.task_routing_service import resolve_assignee_for_application, resolve_routed_staff

    now_ts = timezone.now()
    deadline = now_ts + timedelta(hours=24)
    deadline_label = timezone.localtime(deadline).strftime("%Y-%m-%d %H:%M")
    marker = f"[auto_task:payment-processing:{application.id}]"
    routed = resolve_routed_staff(application, task_type="form_filling")
    assignee = resolve_assignee_for_application(
        application,
        task_type="form_filling",
        roles=["case_processor", "reviewer", "ops_manager"],
    )
    assignment_source = "routing" if routed and assignee and routed.id == assignee.id else "auto"
    description = (
        f"{marker} Case {application.reference_number}: Payment confirmed and documents are ready. "
        f"Start form filling now. Deadline: {deadline_label}."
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
    if kanban in {"PAYMENT_PENDING", "ASSESSMENT_COMPLETED"}:
        ensure_payment_pending_wait_task(application, actor=actor)
    elif kanban == "REVIEW_PENDING":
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
