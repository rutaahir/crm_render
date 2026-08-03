"""User + admin APIs for document deletion requests after service completion."""

from __future__ import annotations

import logging

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from django.utils.html import escape
from rest_framework import permissions, status
from rest_framework.views import APIView

from core.auth import FlexibleApplicationJWTAuthentication, StaffJWTAuthentication, StaffRolePermission
from core.document_storage import purge_application_documents_from_server
from core.email_branding import get_frontend_base_url, render_email_html
from core.models import Application, DocumentDeletionRequest, StaffUser
from core.services.email_delivery_log_service import send_tracked_email
from core.services.task_notification_recipients import admin_ops_notification_targets
from core.views import _log_staff_audit_action, _upsert_admin_alert, api_error, api_success, get_or_create_core_user

logger = logging.getLogger(__name__)

ELIGIBLE_STATUSES = {"completed", "dispatched", "closed", "approved"}
ELIGIBLE_STAGES = {"closed", "decision_received"}


def application_eligible_for_doc_deletion(app: Application) -> bool:
    if getattr(app, "documents_deleted", False):
        return False
    status_value = (app.application_status or "").strip().lower()
    stage_value = (app.current_stage or "").strip().lower()
    if status_value in ELIGIBLE_STATUSES:
        return True
    if stage_value in ELIGIBLE_STAGES:
        return True
    if getattr(app, "completion_date", None):
        return True
    return False


def snapshot_fields(app: Application) -> dict:
    service = getattr(app, "service", None)
    return {
        "reference_number": (app.reference_number or "").strip(),
        "file_number": (app.file_number or "").strip(),
        "customer_email": (getattr(app.user, "email", "") or "").strip().lower(),
        "service_name": (getattr(service, "service_name", "") or "").strip(),
        "service_type": (getattr(service, "service_type", "") or app.case_type or "").strip(),
    }


def deletion_request_payload(row: DocumentDeletionRequest) -> dict:
    return {
        "id": row.id,
        "application_id": row.application_id,
        "status": row.status,
        "reason": row.reason or "",
        "reference_number": row.reference_number or "",
        "file_number": row.file_number or "",
        "customer_email": row.customer_email or "",
        "service_name": row.service_name or "",
        "service_type": row.service_type or "",
        "requested_at": row.requested_at.isoformat() if row.requested_at else None,
        "reviewed_by_name": row.reviewed_by_name or "",
        "reviewed_at": row.reviewed_at.isoformat() if row.reviewed_at else None,
        "review_notes": row.review_notes or "",
        "executed_at": row.executed_at.isoformat() if row.executed_at else None,
        "executed_by": row.executed_by or "",
        "documents_deleted": bool(getattr(row.application, "documents_deleted", False))
        if getattr(row, "application_id", None)
        else False,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def notify_staff_document_deletion_requested(
    row: DocumentDeletionRequest,
    *,
    is_reminder: bool = False,
) -> None:
    """Email + console alert for admin/ops when a customer requests document deletion."""
    reference = (row.reference_number or f"APP-{row.application_id}").strip()
    file_number = (row.file_number or reference).strip()
    customer = (row.customer_email or "Customer").strip()
    service = (row.service_name or row.service_type or "Service").strip()
    reason = (row.reason or "").strip() or "No reason provided"
    docs_url = f"{get_frontend_base_url()}/admin/docs"
    now_ts = timezone.now()
    alert_title = (
        "Reminder: document deletion request" if is_reminder else "Document deletion request"
    )
    alert_message = (
        f"{'Still pending — ' if is_reminder else ''}"
        f"{customer} requested document deletion for {reference} "
        f"({service}). Review at Documents."
    )

    try:
        _upsert_admin_alert(
            key=f"doc_deletion_request:{row.id}",
            alert_type="follow_up_required",
            severity="medium",
            title=alert_title,
            message=alert_message,
            source_reference=reference,
            metadata={
                "application_id": row.application_id,
                "deletion_request_id": row.id,
                "notify_roles": ["admin", "ops_manager"],
                "action_reminder": True,
                "last_staff_emailed_at": now_ts.isoformat(),
            },
        )
    except Exception:
        logger.exception("Failed to create admin alert for document deletion request %s", row.id)

    targets = admin_ops_notification_targets()
    recipients = targets.get("emails") or []
    if not recipients:
        logger.warning("No admin/ops emails for document deletion request %s", row.id)
        row.last_staff_notified_at = now_ts
        row.save(update_fields=["last_staff_notified_at", "updated_at"])
        return

    intro = (
        "Reminder: a document deletion request is still waiting for admin approval."
        if is_reminder
        else "A customer requested deletion of uploaded documents after service completion."
    )
    email_title = "Reminder: document deletion request" if is_reminder else "Document deletion request"
    plain = (
        f"{intro}\n\n"
        f"Request ID: {row.id}\n"
        f"Reference: {reference}\n"
        f"File number: {file_number}\n"
        f"Customer: {customer}\n"
        f"Service: {service}\n"
        f"Reason: {reason}\n\n"
        f"Review and approve/reject: {docs_url}"
    )
    html = render_email_html(
        email_title,
        (
            f"<p>{escape(intro)}</p>"
            f"<p><strong>Request ID:</strong> {row.id}<br/>"
            f"<strong>Reference:</strong> {escape(reference)}<br/>"
            f"<strong>File number:</strong> {escape(file_number)}<br/>"
            f"<strong>Customer:</strong> {escape(customer)}<br/>"
            f"<strong>Service:</strong> {escape(service)}<br/>"
            f"<strong>Reason:</strong> {escape(reason)}</p>"
        ),
        cta_label="Open Documents",
        cta_url=docs_url,
        footer_tagline="Admin Console",
    )
    try:
        send_tracked_email(
            subject=f"FlyOCI — {email_title} ({reference})",
            message=plain,
            recipient_list=recipients,
            html_message=html,
            recipient_type="staff",
            context_label=(
                "document_deletion_reminder" if is_reminder else "document_deletion_requested"
            ),
            application_reference=reference,
            triggered_by=customer if not is_reminder else "system",
            fail_silently=not settings.DEBUG,
        )
    except Exception:
        logger.exception("Failed to email staff about document deletion request %s", row.id)

    row.last_staff_notified_at = now_ts
    row.save(update_fields=["last_staff_notified_at", "updated_at"])


def get_owned_application(request, reference_number: str) -> Application | None:
    if isinstance(request.user, StaffUser):
        return (
            Application.objects.select_related("user", "service")
            .filter(reference_number=reference_number)
            .first()
        )
    core_user = get_or_create_core_user(request.user)
    if not core_user:
        return None
    return (
        Application.objects.select_related("user", "service")
        .filter(reference_number=reference_number, user=core_user)
        .first()
    )


class ApplicationDocumentDeletionRequestAPIView(APIView):
    authentication_classes = [FlexibleApplicationJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, reference_number: str):
        app = get_owned_application(request, reference_number)
        if not app:
            return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        rows = list(
            DocumentDeletionRequest.objects.filter(application=app).order_by("-requested_at", "-id")[:50]
        )
        open_row = next(
            (row for row in rows if row.status in {DocumentDeletionRequest.STATUS_PENDING, DocumentDeletionRequest.STATUS_APPROVED}),
            None,
        )
        return api_success(
            "Document deletion requests loaded.",
            {
                "eligible": application_eligible_for_doc_deletion(app),
                "documents_deleted": bool(app.documents_deleted),
                "documents_deleted_at": app.documents_deleted_at.isoformat() if app.documents_deleted_at else None,
                "open_request": deletion_request_payload(open_row) if open_row else None,
                "requests": [deletion_request_payload(row) for row in rows],
            },
        )

    def post(self, request, reference_number: str):
        if isinstance(request.user, StaffUser):
            return api_error("Staff cannot create customer deletion requests here.", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

        app = get_owned_application(request, reference_number)
        if not app:
            return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        if app.documents_deleted:
            return api_error("Documents were already deleted from the server.", error_code="ALREADY_DELETED")

        if not application_eligible_for_doc_deletion(app):
            return api_error(
                "Document deletion can only be requested after your service is completed.",
                error_code="NOT_ELIGIBLE",
            )

        if DocumentDeletionRequest.objects.filter(
            application=app,
            status__in=[DocumentDeletionRequest.STATUS_PENDING, DocumentDeletionRequest.STATUS_APPROVED],
        ).exists():
            return api_error(
                "A deletion request is already pending or approved for this application.",
                error_code="REQUEST_EXISTS",
            )

        data = request.data if isinstance(request.data, dict) else {}
        reason = str(data.get("reason") or "").strip()[:2000]
        snap = snapshot_fields(app)

        row = DocumentDeletionRequest.objects.create(
            application=app,
            user=app.user,
            status=DocumentDeletionRequest.STATUS_PENDING,
            reason=reason,
            **snap,
        )
        notify_staff_document_deletion_requested(row)
        return api_success(
            "Deletion request submitted. An admin will review it shortly.",
            {"request": deletion_request_payload(row)},
            http_status=status.HTTP_201_CREATED,
        )


class ApplicationDocumentDeletionExecuteAPIView(APIView):
    authentication_classes = [FlexibleApplicationJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, reference_number: str, request_id: int):
        if isinstance(request.user, StaffUser):
            return api_error(
                "Use the admin documents tools for staff deletion.",
                error_code="FORBIDDEN",
                http_status=status.HTTP_403_FORBIDDEN,
            )

        app = get_owned_application(request, reference_number)
        if not app:
            return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        try:
            row = DocumentDeletionRequest.objects.select_related("application").get(
                pk=request_id,
                application=app,
                user=app.user,
            )
        except DocumentDeletionRequest.DoesNotExist:
            return api_error("Deletion request not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        if row.status != DocumentDeletionRequest.STATUS_APPROVED:
            return api_error(
                "This request must be approved by admin before you can delete documents.",
                error_code="NOT_APPROVED",
            )

        if app.documents_deleted and not app.documents.exists():
            row.status = DocumentDeletionRequest.STATUS_EXECUTED
            row.executed_at = timezone.now()
            row.executed_by = DocumentDeletionRequest.EXECUTED_BY_USER
            row.save(update_fields=["status", "executed_at", "executed_by", "updated_at"])
            return api_success(
                "Documents were already deleted.",
                {"request": deletion_request_payload(row)},
            )

        with transaction.atomic():
            result = purge_application_documents_from_server(app)
            row.status = DocumentDeletionRequest.STATUS_EXECUTED
            row.executed_at = timezone.now()
            row.executed_by = DocumentDeletionRequest.EXECUTED_BY_USER
            row.save(update_fields=["status", "executed_at", "executed_by", "updated_at"])
            row.application = app

        payload = deletion_request_payload(row)
        payload["purge"] = result
        return api_success("Documents deleted from FlyOCI servers.", {"request": payload})


class AdminDocumentDeletionRequestListAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    required_module = "docs"

    def get(self, request):
        qs = DocumentDeletionRequest.objects.select_related("application", "user").order_by(
            "-requested_at",
            "-id",
        )

        status_filter = str(request.query_params.get("status") or "").strip().lower()
        if status_filter and status_filter != "all":
            qs = qs.filter(status=status_filter)

        service = str(request.query_params.get("service") or "").strip()
        if service:
            qs = qs.filter(Q(service_type__icontains=service) | Q(service_name__icontains=service))

        q = str(request.query_params.get("q") or "").strip()
        if q:
            qs = qs.filter(
                Q(customer_email__icontains=q)
                | Q(reference_number__icontains=q)
                | Q(file_number__icontains=q)
                | Q(service_name__icontains=q)
            )

        date_from = str(request.query_params.get("date_from") or "").strip()
        date_to = str(request.query_params.get("date_to") or "").strip()
        if date_from:
            parsed = parse_datetime(date_from) or parse_date(date_from)
            if parsed:
                if hasattr(parsed, "hour"):
                    qs = qs.filter(requested_at__gte=parsed)
                else:
                    qs = qs.filter(requested_at__date__gte=parsed)
        if date_to:
            parsed = parse_datetime(date_to) or parse_date(date_to)
            if parsed:
                if hasattr(parsed, "hour"):
                    qs = qs.filter(requested_at__lte=parsed)
                else:
                    qs = qs.filter(requested_at__date__lte=parsed)

        try:
            limit = min(max(int(request.query_params.get("limit") or 100), 1), 300)
        except (TypeError, ValueError):
            limit = 100

        rows = list(qs[:limit])
        return api_success(
            "Document deletion requests loaded.",
            {
                "requests": [deletion_request_payload(row) for row in rows],
                "count": len(rows),
            },
        )


class AdminDocumentDeletionRequestApproveAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    required_module = "docs"

    def post(self, request, request_id: int):
        try:
            row = DocumentDeletionRequest.objects.select_related("application").get(pk=request_id)
        except DocumentDeletionRequest.DoesNotExist:
            return api_error("Request not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        if row.status != DocumentDeletionRequest.STATUS_PENDING:
            return api_error("Only pending requests can be approved.", error_code="INVALID_STATUS")

        data = request.data if isinstance(request.data, dict) else {}
        notes = str(data.get("review_notes") or data.get("notes") or "").strip()[:2000]
        staff = request.user if isinstance(request.user, StaffUser) else None

        row.status = DocumentDeletionRequest.STATUS_APPROVED
        row.reviewed_by_staff_id = getattr(staff, "id", None)
        row.reviewed_by_name = (getattr(staff, "full_name", "") or getattr(staff, "username", "") or "").strip()
        row.reviewed_at = timezone.now()
        row.review_notes = notes
        row.save(
            update_fields=[
                "status",
                "reviewed_by_staff_id",
                "reviewed_by_name",
                "reviewed_at",
                "review_notes",
                "updated_at",
            ]
        )
        _log_staff_audit_action(
            staff,
            "document_deletion_approved",
            target=row.reference_number or str(row.application_id),
            ip_address=request.META.get("REMOTE_ADDR"),
        )
        try:
            from core.models import AdminAlert

            AdminAlert.objects.filter(key=f"doc_deletion_request:{row.id}", status__in=["open", "acknowledged"]).update(
                status="resolved",
                resolved_at=timezone.now(),
            )
        except Exception:
            logger.exception("Failed to resolve admin alert for deletion request %s", row.id)
        return api_success("Deletion request approved. Customer can now delete documents.", {"request": deletion_request_payload(row)})


class AdminDocumentDeletionRequestRejectAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    required_module = "docs"

    def post(self, request, request_id: int):
        try:
            row = DocumentDeletionRequest.objects.select_related("application").get(pk=request_id)
        except DocumentDeletionRequest.DoesNotExist:
            return api_error("Request not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        if row.status != DocumentDeletionRequest.STATUS_PENDING:
            return api_error("Only pending requests can be rejected.", error_code="INVALID_STATUS")

        data = request.data if isinstance(request.data, dict) else {}
        notes = str(data.get("review_notes") or data.get("notes") or "").strip()[:2000]
        staff = request.user if isinstance(request.user, StaffUser) else None

        row.status = DocumentDeletionRequest.STATUS_REJECTED
        row.reviewed_by_staff_id = getattr(staff, "id", None)
        row.reviewed_by_name = (getattr(staff, "full_name", "") or getattr(staff, "username", "") or "").strip()
        row.reviewed_at = timezone.now()
        row.review_notes = notes
        row.save(
            update_fields=[
                "status",
                "reviewed_by_staff_id",
                "reviewed_by_name",
                "reviewed_at",
                "review_notes",
                "updated_at",
            ]
        )
        _log_staff_audit_action(
            staff,
            "document_deletion_rejected",
            target=row.reference_number or str(row.application_id),
            ip_address=request.META.get("REMOTE_ADDR"),
        )
        try:
            from core.models import AdminAlert

            AdminAlert.objects.filter(key=f"doc_deletion_request:{row.id}", status__in=["open", "acknowledged"]).update(
                status="resolved",
                resolved_at=timezone.now(),
            )
        except Exception:
            logger.exception("Failed to resolve admin alert for deletion request %s", row.id)
        return api_success("Deletion request rejected.", {"request": deletion_request_payload(row)})
