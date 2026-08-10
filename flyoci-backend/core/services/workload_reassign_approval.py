"""Workload settings + leave-time peer-reassign approval flow."""

from __future__ import annotations

import logging
from html import escape

from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.views import APIView

from core.auth import StaffJWTAuthentication, StaffRolePermission
from core.email_branding import render_email_html
from core.models import AdminAlert, StaffLeave, StaffUser, Task, TaskReassignRequest, WorkloadSettings
from core.services.task_notification_service import notify_staff_task_assigned
from core.views import api_error, api_success

logger = logging.getLogger(__name__)

REASSIGN_APPROVAL_ALERT_TYPE = "task_reassign_pending"


def get_workload_settings() -> WorkloadSettings:
    row, _ = WorkloadSettings.objects.get_or_create(pk=1)
    return row


def workload_settings_payload(row: WorkloadSettings) -> dict:
    return {
        "require_admin_approval_on_leave_reassign": bool(row.require_admin_approval_on_leave_reassign),
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "updated_by_id": row.updated_by_id,
        "updated_by_name": (row.updated_by.full_name if row.updated_by_id else "") or "",
    }


def staff_on_leave_today(staff: StaffUser) -> StaffLeave | None:
    if not staff:
        return None
    return (
        StaffLeave.objects.filter(staff_id=staff.id, date=timezone.localdate())
        .order_by("-id")
        .first()
    )


def _admin_emails() -> list[str]:
    return list(
        StaffUser.objects.filter(role="admin", is_active=True)
        .exclude(email__isnull=True)
        .exclude(email__exact="")
        .values_list("email", flat=True)
    )


def _reassign_request_payload(row: TaskReassignRequest) -> dict:
    task = row.task
    app = getattr(task, "application", None)
    ref = ""
    if app is not None:
        ref = (getattr(app, "reference_number", None) or getattr(app, "file_number", None) or "") or ""
    return {
        "id": row.id,
        "status": row.status,
        "task_id": row.task_id,
        "task_type": task.task_type if task else "",
        "application_reference": ref,
        "from_staff_id": row.from_staff_id,
        "from_staff_name": row.from_staff.full_name if row.from_staff_id else "",
        "to_staff_id": row.to_staff_id,
        "to_staff_name": row.to_staff.full_name if row.to_staff_id else "",
        "requested_by_id": row.requested_by_id,
        "requested_by_name": row.requested_by.full_name if row.requested_by_id else "",
        "note": row.note or "",
        "review_note": row.review_note or "",
        "reviewed_by_id": row.reviewed_by_id,
        "reviewed_by_name": (row.reviewed_by.full_name if row.reviewed_by_id else "") or "",
        "reviewed_at": row.reviewed_at.isoformat() if row.reviewed_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _notify_admin_pending_reassign(req: TaskReassignRequest) -> None:
    task = req.task
    app = getattr(task, "application", None)
    ref = ""
    if app is not None:
        ref = (getattr(app, "reference_number", None) or getattr(app, "file_number", None) or str(app.id)) or ""
    from_name = req.from_staff.full_name if req.from_staff_id else "Staff"
    to_name = req.to_staff.full_name if req.to_staff_id else "Colleague"
    title = "Staff reassign needs approval"
    message = (
        f"{from_name} requested reassigning task #{task.id} "
        f"({ref or 'case'}) to {to_name}. Approve or reject under Workload → Reassigns."
    )
    key = f"task-reassign-pending:{req.id}"
    now = timezone.now()
    alert, created = AdminAlert.objects.get_or_create(
        key=key,
        defaults={
            "alert_type": REASSIGN_APPROVAL_ALERT_TYPE,
            "severity": "high",
            "status": "open",
            "title": title,
            "message": message,
            "source_reference": ref or f"task:{task.id}",
            "metadata": {
                "reassign_request_id": req.id,
                "task_id": task.id,
                "from_staff_id": req.from_staff_id,
                "to_staff_id": req.to_staff_id,
                "notify_roles": ["admin"],
            },
            "occurrences": 1,
            "first_seen_at": now,
            "last_seen_at": now,
        },
    )
    if not created:
        alert.status = "open"
        alert.severity = "high"
        alert.alert_type = REASSIGN_APPROVAL_ALERT_TYPE
        alert.title = title
        alert.message = message
        alert.last_seen_at = now
        alert.occurrences = (alert.occurrences or 0) + 1
        meta = alert.metadata if isinstance(alert.metadata, dict) else {}
        meta.update(
            {
                "reassign_request_id": req.id,
                "task_id": task.id,
                "from_staff_id": req.from_staff_id,
                "to_staff_id": req.to_staff_id,
                "notify_roles": ["admin"],
            }
        )
        alert.metadata = meta
        alert.save(
            update_fields=[
                "status",
                "severity",
                "alert_type",
                "title",
                "message",
                "last_seen_at",
                "occurrences",
                "metadata",
                "updated_at",
            ]
        )

    recipients = _admin_emails()
    if not recipients:
        return
    subject = f"FlyOCI — Approve staff reassign ({ref or f'task {task.id}'})"
    body = (
        f"{from_name} asked to reassign task #{task.id} ({ref or 'n/a'}) "
        f"to {to_name}.\n\nOpen Admin → Workload → Reassigns to approve or reject."
    )
    try:
        send_mail(
            subject=subject,
            message=body,
            from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
            recipient_list=recipients,
            html_message=render_email_html(
                subject,
                f"<p>{escape(body).replace(chr(10), '<br/>')}</p>",
                footer_tagline="Workload · Leave Reassign Approval",
            ),
            fail_silently=not getattr(settings, "DEBUG", False),
        )
    except Exception:
        logger.exception("Failed to email admin about pending reassign request %s", req.id)


def create_pending_reassign_request(
    *,
    task: Task,
    actor: StaffUser,
    target: StaffUser,
    note: str = "",
    from_staff: StaffUser | None = None,
) -> TaskReassignRequest:
    # Cancel any older pending request for the same task from this actor.
    TaskReassignRequest.objects.filter(
        task=task,
        requested_by=actor,
        status="pending",
    ).update(status="cancelled", updated_at=timezone.now())

    req = TaskReassignRequest.objects.create(
        task=task,
        from_staff=from_staff or actor,
        to_staff=target,
        requested_by=actor,
        status="pending",
        note=(note or "").strip(),
    )
    _notify_admin_pending_reassign(req)
    return req


def apply_reassign_request(*, req: TaskReassignRequest, reviewer: StaffUser, approve: bool, review_note: str = "") -> TaskReassignRequest:
    if req.status != "pending":
        raise ValueError("Request is not pending.")

    req.reviewed_by = reviewer
    req.reviewed_at = timezone.now()
    req.review_note = (review_note or "").strip()

    if approve:
        task = Task.objects.select_related("application", "application__user").filter(id=req.task_id).first()
        if not task:
            raise ValueError("Task no longer exists.")
        # Only apply if the task is still with the requester (or unassigned).
        if task.assigned_staff_id and int(task.assigned_staff_id) not in {int(req.from_staff_id), int(req.requested_by_id)}:
            raise ValueError("Task is no longer assigned to the requester; cannot approve.")
        target = StaffUser.objects.filter(id=req.to_staff_id, is_active=True).first()
        if not target:
            raise ValueError("Target staff is inactive or missing.")
        if getattr(target, "access_scope", "all") == "easyfly_only":
            raise ValueError("EasyFly-only staff cannot receive FlyOCI cases.")

        task.assigned_staff = target
        task.updated_at = timezone.now()
        task.save(update_fields=["assigned_staff", "updated_at"])
        notify_staff_task_assigned(task, assigned_by=reviewer, assignment_source="admin", staff=target)
        req.status = "approved"
    else:
        req.status = "rejected"

    req.save(
        update_fields=["status", "reviewed_by", "reviewed_at", "review_note", "updated_at"]
    )
    AdminAlert.objects.filter(key=f"task-reassign-pending:{req.id}").update(
        status="resolved",
        resolved_at=timezone.now(),
        last_seen_at=timezone.now(),
    )
    return req


class AdminWorkloadSettingsAPIView(APIView):
    """Read/update leave-reassign approval toggle (admin write; staff may read)."""

    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated, StaffRolePermission]
    allowed_staff_roles = ["admin", "ops_manager", "case_processor", "reviewer", "support_agent"]
    required_modules = ["settings", "workload", "kanban"]

    def get(self, request):
        row = get_workload_settings()
        return api_success("Workload settings loaded.", workload_settings_payload(row))

    def patch(self, request):
        actor = request.user if isinstance(request.user, StaffUser) else None
        if not actor or actor.role != "admin":
            return api_error(
                "Only admin can update this setting.",
                error_code="FORBIDDEN",
                http_status=status.HTTP_403_FORBIDDEN,
            )
        if "require_admin_approval_on_leave_reassign" not in request.data:
            return api_error(
                "require_admin_approval_on_leave_reassign is required.",
                error_code="VALIDATION_ERROR",
            )
        raw = request.data.get("require_admin_approval_on_leave_reassign")
        enabled = str(raw).strip().lower() in {"1", "true", "yes", "on"} if not isinstance(raw, bool) else bool(raw)

        row = get_workload_settings()
        row.require_admin_approval_on_leave_reassign = enabled
        row.updated_by = actor
        row.save(update_fields=["require_admin_approval_on_leave_reassign", "updated_by", "updated_at"])
        return api_success("Workload settings updated.", workload_settings_payload(row))


class AdminTaskReassignRequestListAPIView(APIView):
    """List pending (or filtered) leave-reassign approval requests."""

    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated, StaffRolePermission]
    allowed_staff_roles = ["admin", "ops_manager"]
    required_modules = ["workload", "settings", "kanban"]

    def get(self, request):
        status_filter = str(request.query_params.get("status") or "pending").strip().lower()
        qs = TaskReassignRequest.objects.select_related(
            "task",
            "task__application",
            "from_staff",
            "to_staff",
            "requested_by",
            "reviewed_by",
        )
        if status_filter and status_filter != "all":
            qs = qs.filter(status=status_filter)
        rows = [_reassign_request_payload(r) for r in qs.order_by("-created_at")[:100]]
        return api_success("Reassign requests loaded.", {"requests": rows, "count": len(rows)})


class AdminTaskReassignRequestDecisionAPIView(APIView):
    """Approve or reject a pending peer reassign request."""

    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated, StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_modules = ["workload", "settings", "kanban"]

    def post(self, request, request_id: int):
        actor = request.user if isinstance(request.user, StaffUser) else None
        if not actor or actor.role != "admin":
            return api_error("Only admin can decide reassign requests.", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

        decision = str(request.data.get("decision") or "").strip().lower()
        if decision not in {"approve", "reject"}:
            return api_error("decision must be approve or reject.", error_code="VALIDATION_ERROR")

        req = (
            TaskReassignRequest.objects.select_related(
                "task", "task__application", "from_staff", "to_staff", "requested_by"
            )
            .filter(id=request_id)
            .first()
        )
        if not req:
            return api_error("Request not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        if req.status != "pending":
            return api_error("Request is not pending.", error_code="INVALID_STATE", http_status=status.HTTP_400_BAD_REQUEST)

        try:
            updated = apply_reassign_request(
                req=req,
                reviewer=actor,
                approve=(decision == "approve"),
                review_note=str(request.data.get("review_note") or ""),
            )
        except ValueError as exc:
            return api_error(str(exc), error_code="INVALID_STATE", http_status=status.HTTP_400_BAD_REQUEST)

        updated = TaskReassignRequest.objects.select_related(
            "task", "task__application", "from_staff", "to_staff", "requested_by", "reviewed_by"
        ).get(pk=updated.pk)
        return api_success(
            "Reassign request approved." if decision == "approve" else "Reassign request rejected.",
            _reassign_request_payload(updated),
        )
