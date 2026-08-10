"""One document-review workload task per case per upload round."""
from __future__ import annotations

import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from core.models import Application, Document, StaffUser, Task

logger = logging.getLogger(__name__)

PENDING_TASK_STATUSES = ["new", "in_progress", "blocked"]
REVIEW_SLA_HOURS = 24


def required_audit_document_types(application: Application) -> list[str]:
    required_document_types = ["passport", "proof_of_address", "photograph"]
    service_type = getattr(getattr(application, "service", None), "service_type", "") or ""

    if service_type in {"new_oci", "oci_renewal", "oci_update", "apostille", "document_audit"}:
        required_document_types.append("old_oci")

    if application.case_type == "passport" or service_type == "passport_renewal":
        required_document_types.append("signature")

    return list(dict.fromkeys(required_document_types))


def resolve_upload_round(application: Application, *, is_reupload: bool | None = None) -> str:
    if is_reupload:
        if application.correction_resubmitted_at:
            return f"resubmit-{int(application.correction_resubmitted_at.timestamp())}"
        if application.correction_requested_at:
            return f"reupload-{int(application.correction_requested_at.timestamp())}"
        return "reupload"

    if application.audit_fee_paid_at:
        stage = (application.current_stage or "").strip().lower()
        if stage in {"audit_pending", "email_confirmed", "registered", "docs_received"}:
            return f"audit-submitted-{int(application.audit_fee_paid_at.timestamp())}"

    case_type = (getattr(application, "case_type", "") or "").strip().lower()
    stage = (application.current_stage or "").strip().lower()
    status = (application.application_status or "").strip().lower()
    if case_type == "apostille" or stage == "initial_review":
        ts = application.updated_at or application.application_date or timezone.now()
        return f"apostille-precheck-{int(ts.timestamp())}"

    return "initial"


def _review_task_marker(application_id: int, upload_round: str) -> str:
    return f"[review_task:document-review:{application_id}:{upload_round}]"


def _document_type_labels(application: Application) -> str:
    seen: set[str] = set()
    labels: list[str] = []
    type_labels = dict(Document.DOCUMENT_TYPES)
    for doc_type in application.documents.values_list("document_type", flat=True):
        label = type_labels.get(doc_type, str(doc_type).replace("_", " ").title())
        key = label.lower()
        if key in seen:
            continue
        seen.add(key)
        labels.append(label)
    return ", ".join(labels) if labels else "documents"


def _cancel_other_open_review_tasks(application: Application, keep_marker: str) -> None:
    now_ts = timezone.now()
    others = Task.objects.filter(
        application=application,
        task_type="document_review",
        status__in=PENDING_TASK_STATUSES,
    ).exclude(description__icontains=keep_marker)
    for task in others:
        notes = (task.completion_notes or "").strip()
        task.completion_notes = (
            f"{notes}\nSuperseded by a consolidated document review task.".strip()
            if notes
            else "Superseded by a consolidated document review task."
        )
        task.status = "cancelled"
        task.completed_at = now_ts
        task.updated_at = now_ts
        task.save(update_fields=["completion_notes", "status", "completed_at", "updated_at"])


def ensure_document_review_task(
    application_id: int,
    *,
    upload_round: str,
    is_reupload: bool | None = None,
) -> Task | None:
    """
    Create at most one open document_review task per case per upload round.
    Safe under parallel multi-file uploads (DB lock + unique description marker).
    """
    with transaction.atomic():
        application = (
            Application.objects.select_for_update()
            .select_related("service")
            .filter(id=application_id)
            .first()
        )
        if not application:
            return None

        uploaded_types = set(application.documents.values_list("document_type", flat=True))
        round_key = upload_round or resolve_upload_round(application, is_reupload=is_reupload)
        if not uploaded_types and not round_key.startswith(
            ("audit-submitted", "resubmit", "reupload", "apostille-precheck")
        ):
            return None
        task_marker = _review_task_marker(application.id, round_key)

        existing = (
            Task.objects.filter(
                application=application,
                description__icontains=task_marker,
                status__in=PENDING_TASK_STATUSES,
            )
            .order_by("-id")
            .first()
        )
        if existing:
            return existing

        _cancel_other_open_review_tasks(application, task_marker)

        now_ts = timezone.now()
        deadline = now_ts + timedelta(hours=REVIEW_SLA_HOURS)
        doc_types = _document_type_labels(application) if uploaded_types else "awaiting customer documents"
        if round_key.startswith("resubmit-") or round_key.startswith("reupload-"):
            action_label = "Re-uploaded documents"
        elif round_key.startswith("audit-submitted-"):
            action_label = "Audit submitted"
        else:
            action_label = "Uploaded documents"

        description = (
            f"{task_marker} Case {application.reference_number}: {action_label} ({doc_types}). "
            f"Please review within {REVIEW_SLA_HOURS} hours."
        )

        from core.services.task_routing_service import resolve_assignee_for_application, resolve_routed_staff
        from core.services.task_notification_service import notify_staff_task_assigned

        routed = resolve_routed_staff(application, task_type="document_review")
        assignee = resolve_assignee_for_application(
            application,
            task_type="document_review",
            roles=["case_processor", "reviewer", "ops_manager"],
        )
        assignment_source = "routing" if routed else "auto"

        task = Task.objects.create(
            application=application,
            assigned_staff=assignee,
            created_by=application.user,
            task_type="document_review",
            description=description,
            status="new",
            priority="high",
            deadline=deadline,
            sla_hours=REVIEW_SLA_HOURS,
        )
        if assignee:
            notify_staff_task_assigned(task, assignment_source=assignment_source, staff=assignee)

        audit_logs = application.audit_logs if isinstance(application.audit_logs, list) else []
        audit_logs.append(
            {
                "action": "review_task_created",
                "actor": "system",
                "timestamp": now_ts.isoformat(),
                "metadata": {
                    "marker": round_key,
                    "task_id": task.id,
                    "document_types": doc_types,
                    "deadline": deadline.isoformat(),
                },
            }
        )
        application.audit_logs = audit_logs
        application.save(update_fields=["audit_logs", "updated_at"])
        return task
