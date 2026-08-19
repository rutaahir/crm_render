"""Public and admin HTTP API for Apostille (extends Application / Document / audit_logs)."""

from __future__ import annotations

import json
import logging
from decimal import Decimal
from urllib.parse import quote
from uuid import uuid4

from django.conf import settings
from django.core.mail import send_mail

from core.services.email_delivery_log_service import send_tracked_email
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from core.apostille_support import (
    append_audit_log,
    apostille_document_type_from_logs,
    build_apostille_public_case_summary,
    build_precheck_notes,
    document_type_label,
    extract_messages_from_audit_logs,
    generate_apostille_file_number,
    generate_fo_reference_number,
    get_or_create_user_for_apostille,
    is_apostille_application,
    mark_admin_messages_read,
    payment_verified_for_public,
    public_status_logs,
    quoted_fee_decimal,
    resolve_apostille_service,
    resolve_document_full_path,
    save_apostille_document,
)
from core.auth import StaffJWTAuthentication
from core.encryption import decrypt_file
from core.models import AdminAlert, Application, Document, StaffUser
from core.services.task_completion_service import sync_workload_tasks_for_stage
from core.views import _decrypt_bytes_aes256, _send_ops_manager_alert_email
from core.currency_helper import to_minor_units
from core.stripe_helper import build_stripe_return_urls, create_stripe_checkout_session, verify_stripe_checkout_session
from core.serializers import ApostillePreCheckSerializer, ApostilleTrackLookupSerializer

logger = logging.getLogger(__name__)

APOSTILLE_ALERT_ROLES = ["admin", "ops_manager", "case_processor", "reviewer", "support_agent"]


def _apostille_status_to_stage(status_value: str) -> str:
    normalized = (status_value or "").strip().lower()
    status_to_stage = {
        "draft": "registered",
        "under_review": "initial_review",
        "approved": "payment_pending",
        "payment_pending": "payment_pending",
        "final_submission_pending": "submitted",
        "processing": "in_preparation",
        "completed": "closed",
        "dispatched": "closed",
        "rejected": "correction_requested",
    }
    return status_to_stage.get(normalized, "initial_review")


def _upsert_apostille_alert(
    *,
    key: str,
    title: str,
    message: str,
    severity: str = "medium",
    alert_type: str = "system",
    source_reference: str = "",
    metadata: dict | None = None,
) -> AdminAlert:
    now_ts = timezone.now()
    alert, created = AdminAlert.objects.get_or_create(
        key=key,
        defaults={
            "alert_type": alert_type,
            "severity": severity,
            "status": "open",
            "title": title,
            "message": message,
            "source_reference": source_reference,
            "metadata": metadata or {},
            "occurrences": 1,
            "first_seen_at": now_ts,
            "last_seen_at": now_ts,
        },
    )

    if created:
        return alert

    alert.alert_type = alert_type
    alert.severity = severity
    alert.title = title
    alert.message = message
    alert.source_reference = source_reference
    alert.metadata = metadata or {}
    alert.last_seen_at = now_ts
    alert.occurrences = (alert.occurrences or 0) + 1
    if alert.status == "resolved":
        alert.status = "open"
        alert.acknowledged_at = None
        alert.resolved_at = None
        alert.resolved_by = None
    alert.save(
        update_fields=[
            "alert_type",
            "severity",
            "title",
            "message",
            "source_reference",
            "metadata",
            "last_seen_at",
            "occurrences",
            "status",
            "acknowledged_at",
            "resolved_at",
            "resolved_by",
            "updated_at",
        ]
    )
    return alert


def _notify_apostille_task_stakeholders(
    app: Application,
    *,
    subject: str,
    message: str,
    event: str = "apostille_task_event",
    alert_key: str | None = None,
    alert_title: str | None = None,
    alert_message: str | None = None,
    task_types: tuple[str, ...] = ("document_review", "audit", "form_review", "submission", "delivery_follow_up"),
) -> None:
    """Email assignee when a task is assigned; otherwise admin + ops_manager only."""
    from core.services.task_notification_recipients import (
        apply_targets_to_alert_metadata,
        resolve_task_related_targets,
    )

    targets = resolve_task_related_targets(app.id, task_types=task_types)
    reference = app.file_number or app.reference_number or ""

    if alert_key:
        metadata = apply_targets_to_alert_metadata(
            {
                "application_id": app.id,
                "file_number": app.file_number,
                "reference_number": app.reference_number,
                "event": event,
            },
            targets,
        )
        _upsert_apostille_alert(
            key=alert_key,
            title=alert_title or subject,
            message=alert_message or message,
            severity="medium",
            source_reference=reference,
            metadata=metadata,
        )

    recipients = list(targets.get("emails") or [])
    if not recipients:
        _send_ops_manager_alert_email(subject, message)
        return

    body_html = "<p>" + message.replace("\n", "</p><p>") + "</p>"
    from core.email_branding import render_email_html

    html = render_email_html(subject, body_html, footer_tagline="Admin Console")
    try:
        send_tracked_email(
            subject=subject,
            message=message,
            recipient_list=recipients,
            html_message=html,
            recipient_type="staff",
            context_label="apostille_notification",
            application_reference=reference,
            triggered_by="system",
            fail_silently=not settings.DEBUG,
        )
    except Exception as exc:
        logger.warning("Apostille task stakeholder notification email failed: %s", exc)


def _handle_apostille_document_request(
    app: Application,
    *,
    actor: StaffUser | None,
    flagged_items: list[dict],
) -> None:
    """Workload task, customer track message, and targeted staff notification."""
    from core.services.review_task_service import ensure_document_review_task, resolve_upload_round
    from core.views import _normalize_flagged_documents

    if not flagged_items:
        return

    round_key = resolve_upload_round(app, is_reupload=True)
    ensure_document_review_task(app.id, upload_round=round_key, is_reupload=True)

    flagged = _normalize_flagged_documents(app)
    doc_lines: list[str] = []
    for item in flagged:
        label = str(item.get("document_name") or item.get("document_type") or "Document").strip()
        reason = str(item.get("issue_reason") or "").strip()
        if reason:
            doc_lines.append(f"• {label}: {reason}")
        else:
            doc_lines.append(f"• {label}")

    request_lines = "\n".join(doc_lines) if doc_lines else "• Please upload corrected documents."
    message_body = (
        "Please re-upload the following document(s) from your tracking page:\n"
        f"{request_lines}"
    )
    actor_label = (actor.username if actor else "staff").strip()
    append_audit_log(
        app,
        action="application_message",
        actor=f"staff:{actor_label}",
        metadata={
            "message_id": str(uuid4()),
            "thread_id": f"application-{app.id}",
            "sender": "admin",
            "message_body": message_body,
            "subject": f"FlyOCI Apostille - Documents requested ({app.file_number})",
            "is_read": False,
        },
    )
    app.save(update_fields=["audit_logs", "updated_at"])

    staff_message = (
        f"Documents requested for apostille case {app.file_number}:\n"
        f"{request_lines}"
    )
    _notify_apostille_task_stakeholders(
        app,
        subject=f"FlyOCI Apostille - Documents requested ({app.file_number})",
        message=staff_message,
        event="documents_requested",
        alert_key=f"apostille:{app.file_number}:documents_requested:{int(timezone.now().timestamp())}",
        alert_title="Apostille documents requested",
        alert_message=staff_message,
        task_types=("document_review",),
    )

    _send_apostille_user_email(
        app.user.email,
        subject=f"FlyOCI Apostille - Documents requested ({app.file_number})",
        message=(
            f"Dear {app.user.first_name or 'Customer'},\n\n"
            f"Your Apostille case {app.file_number} requires corrected documents:\n"
            f"{request_lines}\n\n"
            f"Upload from your tracking page: {_frontend_base()}/track-apostille\n"
        ),
    )


def _notify_apostille_document_reupload(application: Application, document_ids: list[int]) -> None:
    if not document_ids:
        return
    from core.services.document_upload_notification_service import flush_document_upload_notification

    user_name = f"{application.user.first_name or ''} {application.user.last_name or ''}".strip() or application.user.email
    flush_document_upload_notification(
        application_id=application.id,
        document_ids=document_ids,
        user_name=user_name,
        file_number=application.file_number or application.reference_number,
        is_reupload=True,
    )


def _send_apostille_user_email(recipient_email: str, subject: str, message: str) -> None:
    if not recipient_email:
        return
    try:
        send_mail(
            subject=subject,
            message=message,
            from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
            recipient_list=[recipient_email],
            fail_silently=not settings.DEBUG,
        )
    except Exception as exc:
        logger.warning("Apostille user email failed: %s", exc)




def api_success(message, data=None, http_status=status.HTTP_200_OK):
    return Response(
        {
            "status": "success",
            "message": message,
            "data": data,
            "timestamp": timezone.now().isoformat(),
        },
        status=http_status,
    )


def api_error(message, error_code="BAD_REQUEST", http_status=status.HTTP_400_BAD_REQUEST):
    return Response(
        {
            "status": "error",
            "message": message,
            "error_code": error_code,
            "timestamp": timezone.now().isoformat(),
        },
        status=http_status,
    )


def _get_client_ip(request) -> str:
    return (request.META.get("HTTP_X_FORWARDED_FOR") or "").split(",")[0].strip() or request.META.get("REMOTE_ADDR", "") or ""


def _frontend_base() -> str:
    from core.email_branding import get_frontend_base_url

    return get_frontend_base_url()


def _normalize_flagged_documents_input(raw_items) -> list[dict]:
    payload: list[dict] = []
    if not isinstance(raw_items, list):
        return payload
    for index, item in enumerate(raw_items):
        if not isinstance(item, dict):
            name_value = str(item).strip()
            if not name_value:
                continue
            payload.append(
                {
                    "doc_id": f"flagged-{index + 1}",
                    "doc_name": name_value,
                    "issue": f"{name_value} requires correction.",
                    "required_action": f"Please upload a corrected {name_value}.",
                    "status": "needs_fix",
                }
            )
            continue
        doc_type = str(item.get("doc_id") or item.get("document_type") or "").strip()
        doc_name = str(item.get("doc_name") or item.get("document_name") or "").strip()
        issue = str(item.get("issue") or item.get("issue_reason") or "").strip()
        required_action = str(item.get("required_action") or issue).strip()
        if not (doc_type or doc_name or issue):
            continue
        payload.append(
            {
                "doc_id": doc_type or f"flagged-{index + 1}",
                "doc_name": doc_name or doc_type.replace("_", " ").title(),
                "issue": issue or f"{doc_name or doc_type} requires correction.",
                "required_action": required_action or "Please upload a corrected version.",
                "status": str(item.get("status") or "needs_fix"),
            }
        )
    return payload


def _serve_apostille_document_file(document: Document):
    full_path = resolve_document_full_path(document.file_path)
    if not full_path or not full_path.exists():
        return api_error("File not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
    raw = full_path.read_bytes()
    if document.is_encrypted and (document.encryption_algorithm or "").strip() == "Fernet":
        try:
            raw = decrypt_file(raw)
        except Exception as exc:
            return api_error(str(exc), error_code="DECRYPT_ERROR", http_status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    elif document.is_encrypted:
        raw = _decrypt_bytes_aes256(raw)
    name = (document.original_filename or document.stored_filename or f"doc-{document.id}").strip()
    resp = HttpResponse(raw, content_type=document.mime_type or "application/octet-stream")
    resp["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(name)}"
    return resp


def _lookup_apostille_by_file_and_email(file_number: str, email: str) -> Application | None:
    fn = (file_number or "").strip()
    em = (email or "").strip().lower()
    if not fn or not em:
        return None
    return (
        Application.objects.select_related("service", "user")
        .filter(file_number__iexact=fn, user__email__iexact=em)
        .first()
    )


def _resolve_admin_apostille_application(lookup: str) -> Application | None:
    """Resolve apostille case by file_number, FO reference, or numeric application id."""
    key = (lookup or "").strip()
    if not key:
        return None
    qs = Application.objects.select_related("service", "user")
    app = qs.filter(Q(file_number__iexact=key) | Q(reference_number__iexact=key)).first()
    if app is None and key.isdigit():
        app = qs.filter(id=int(key)).first()
    if app is None or not is_apostille_application(app):
        return None
    return app


def _public_track_payload(app: Application) -> dict:
    from core.views import _all_flagged_documents_reuploaded, _build_uploaded_requested_overview, _normalize_flagged_documents

    mark_admin_messages_read(app)
    app.refresh_from_db(
        fields=[
            "audit_logs",
            "updated_at",
            "flagged_documents",
            "correction_requested_at",
            "submission_date",
            "completion_date",
            "kanban_stage",
            "current_stage",
            "full_payment_paid_at",
            "payment_confirmed",
            "full_payment_status",
            "notes",
            "review_note",
            "final_submission_completed",
            "application_date",
        ]
    )
    fee = quoted_fee_decimal(app)
    docs = [
        {
            "id": d.id,
            "name": (d.original_filename or d.document_name or d.stored_filename or "").strip(),
            "document_type": d.document_type,
            "document_type_label": document_type_label(d.document_type),
            "uploaded_at": d.upload_date.isoformat() if d.upload_date else None,
            "downloadable": True,
        }
        for d in Document.objects.filter(application=app).order_by("id")
    ]
    full_name = f"{app.user.first_name or ''} {app.user.last_name or ''}".strip() or (app.user.email or "")
    flagged_documents = _normalize_flagged_documents(app)
    _, reuploaded_documents, pending_documents = _all_flagged_documents_reuploaded(app)
    document_overview = _build_uploaded_requested_overview(app)
    return {
        "file_number": app.file_number or "",
        "full_name": full_name,
        "document_type": apostille_document_type_from_logs(app) or "",
        "status": app.application_status,
        "review_note": (app.review_note or "").strip(),
        "quoted_fee": str(fee) if fee is not None else None,
        "quote_currency": (app.quote_currency or "GBP").strip() or "GBP",
        "payment_verified": payment_verified_for_public(app),
        "final_submission_completed": bool(app.final_submission_completed),
        "correction_requested_at": app.correction_requested_at.isoformat() if app.correction_requested_at else None,
        "created_at": app.application_date.isoformat() if app.application_date else None,
        "updated_at": app.updated_at.isoformat() if app.updated_at else None,
        "messages": extract_messages_from_audit_logs(app),
        "status_logs": public_status_logs(app),
        "documents": docs,
        "flagged_documents": flagged_documents,
        "pending_documents": pending_documents,
        "reuploaded_documents": reuploaded_documents,
        "document_overview": document_overview,
        "delivery": {
            "delivery_name": app.delivery_name,
            "delivery_address_line1": app.delivery_address_line1,
            "delivery_address_line2": app.delivery_address_line2,
            "delivery_city": app.delivery_city,
            "delivery_postcode": app.delivery_postcode,
            "delivery_country": app.delivery_country,
            "delivery_special_instructions": app.delivery_special_instructions,
        },
        "reference_number": app.reference_number or "",
        "case_summary": build_apostille_public_case_summary(app),
    }


class ApostillePreCheckAPIView(APIView):
    permission_classes = [permissions.AllowAny]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def post(self, request):
        # Frontend sends main_documents[]; spec also allows main_document (singular).
        has_main_uploads = bool(request.FILES.get("main_document") or request.FILES.getlist("main_documents"))
        if has_main_uploads:
            return self._multipart_precheck(request)
        serializer = ApostillePreCheckSerializer(data=request.data)
        if not serializer.is_valid():
            return api_error(serializer.errors, error_code="VALIDATION_ERROR")
        return self._json_precheck(serializer.validated_data)

    def _multipart_precheck(self, request):
        email = (request.POST.get("email") or "").strip().lower()
        full_name = (request.POST.get("full_name") or "").strip()
        phone = (request.POST.get("phone") or "").strip()
        country_of_issue = (request.POST.get("country_of_issue") or request.POST.get("country") or "").strip()
        document_type = (request.POST.get("document_type") or "").strip()
        purpose = (request.POST.get("purpose") or "").strip()
        is_notarised = (request.POST.get("is_notarised") or "").strip()
        number_of_documents = (request.POST.get("number_of_documents") or "").strip()
        additional_notes = (request.POST.get("additional_notes") or "").strip()
        if not email or not full_name:
            return api_error("full_name and email are required.", error_code="VALIDATION_ERROR")
        service = resolve_apostille_service()
        if not service:
            return api_error(
                "Apostille service is not configured.",
                error_code="SERVICE_NOT_CONFIGURED",
                http_status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        main_files = request.FILES.getlist("main_documents") or ([] if not request.FILES.get("main_document") else [request.FILES.get("main_document")])
        main_files = [f for f in main_files if f]
        if not main_files:
            return api_error("main_document (or main_documents[]) is required.", error_code="VALIDATION_ERROR")
        try:
            with transaction.atomic():
                core_user = get_or_create_user_for_apostille(email, full_name, phone, country_of_issue)
                file_number = generate_apostille_file_number()
                notes = build_precheck_notes(
                    country_of_issue=country_of_issue,
                    document_type=document_type,
                    purpose=purpose,
                    is_notarised=is_notarised,
                    number_of_documents=number_of_documents,
                    additional_notes=additional_notes,
                )
                app = Application.objects.create(
                    user=core_user,
                    service=service,
                    reference_number=generate_fo_reference_number(),
                    file_number=file_number,
                    magic_link_token=uuid4().hex,
                    case_type="apostille",
                    current_stage="initial_review",
                    application_status="under_review",
                    notes=notes,
                    quote_currency="GBP",
                )
                for idx, main_file in enumerate(main_files):
                    save_apostille_document(
                        app,
                        main_file,
                        label=f"main_document_{idx + 1}",
                        document_type_slug=document_type or "other",
                        friendly_name=getattr(main_file, "name", "") or f"document_{idx + 1}",
                    )
                extras = request.FILES.getlist("additional_documents")
                if not extras and request.FILES.get("additional_document"):
                    extras = [request.FILES.get("additional_document")]
                for idx, extra in enumerate(extras or []):
                    if not extra:
                        continue
                    save_apostille_document(
                        app,
                        extra,
                        label=f"additional_document_{idx + 1}",
                        document_type_slug="other",
                        friendly_name=getattr(extra, "name", "") or f"additional_{idx + 1}",
                    )
                append_audit_log(
                    app,
                    action="apostille_precheck_submitted",
                    actor=f"customer:{email}",
                    metadata={"file_number": file_number, "document_type": document_type or "other"},
                )
                app.save(update_fields=["audit_logs", "updated_at"])
                _notify_apostille_task_stakeholders(
                    app,
                    subject=f"Apostille pre-check submitted - {file_number}",
                    message=f"{full_name} submitted an apostille pre-check for {document_type or 'other'} ({file_number}).",
                    event="precheck_submitted",
                    alert_key=f"apostille:{file_number}:precheck",
                    alert_title="New apostille pre-check submitted",
                    alert_message=f"{full_name} submitted an apostille pre-check for {document_type or 'other'}.",
                )
        except Exception as exc:
            logger.exception("Apostille pre-check failed: %s", exc)
            return api_error("Could not submit pre-check.", error_code="SERVER_ERROR", http_status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        try:
            from core.views import _trigger_audit_submission_workload

            _trigger_audit_submission_workload(app, core_user)
        except Exception as exc:
            logger.warning("Apostille pre-check task creation failed for %s: %s", file_number, exc)

        recipient = email
        try:
            send_mail(
                subject=f"FlyOCI Apostille — file number {file_number}",
                message=(
                    f"Thank you, {full_name}.\n\n"
                    f"Your Apostille pre-check reference is: {file_number}\n"
                    f"Track your case: {_frontend_base()}/track-apostille\n"
                ),
                from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
                recipient_list=[recipient],
                fail_silently=not settings.DEBUG,
            )
        except Exception as exc:
            logger.warning("Apostille confirmation email failed: %s", exc)

        return api_success(
            "Pre-check submitted.",
            {"success": True, "file_number": file_number, "message": "We received your documents and will review them shortly."},
            http_status=status.HTTP_201_CREATED,
        )

    def _json_precheck(self, validated):
        service = resolve_apostille_service()
        if not service:
            return api_error(
                {"service_type": ["Apostille service is not configured."]},
                error_code="SERVICE_NOT_CONFIGURED",
                http_status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        email = str(validated.get("email", "")).strip().lower()
        full_name = str(validated.get("full_name", "")).strip()
        core_user = get_or_create_user_for_apostille(
            email,
            full_name,
            str(validated.get("phone_number", "") or ""),
            str(validated.get("country", "") or ""),
        )
        document_type = str(validated.get("document_type", "")).strip()
        document_issued_in = str(validated.get("document_issued_in", "")).strip()
        purpose = str(validated.get("purpose", "")).strip()
        notes = str(validated.get("notes", "")).strip()
        precheck_notes = [
            "APOSTILLE PRE-CHECK",
            f"Document type: {document_type or 'Not provided'}",
            f"Document issued in: {document_issued_in or 'Not provided'}",
            f"Purpose: {purpose or 'Not provided'}",
        ]
        if notes:
            precheck_notes.append(f"Customer notes: {notes}")
        file_number = generate_apostille_file_number()
        app = Application.objects.create(
            user=core_user,
            service=service,
            reference_number=generate_fo_reference_number(),
            file_number=file_number,
            magic_link_token=uuid4().hex,
            case_type="apostille",
            current_stage="registered",
            application_status="draft",
            notes="\n".join(precheck_notes),
        )
        append_audit_log(
            app,
            action="apostille_precheck_submitted",
            actor=f"customer:{core_user.email or core_user.id}",
            metadata={
                "document_type": document_type or "other",
                "document_issued_in": document_issued_in,
                "purpose": purpose,
                "file_number": file_number,
            },
        )
        app.save(update_fields=["audit_logs", "updated_at"])
        return api_success(
            "Apostille pre-check submitted successfully.",
            {
                "application_id": app.id,
                "reference_number": app.reference_number,
                "file_number": file_number,
                "status": app.application_status,
                "resume_url": f"/dashboard/document-audit?reference={quote(app.reference_number)}&resume=1&service=apostille",
            },
            http_status=status.HTTP_201_CREATED,
        )


class ApostilleTrackPostAPIView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        body = request.data if isinstance(request.data, dict) else {}
        file_number = str(body.get("file_number") or "").strip()
        email = str(body.get("email") or "").strip().lower()
        app = _lookup_apostille_by_file_and_email(file_number, email)
        if not app or not is_apostille_application(app):
            return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        return api_success("Case fetched.", _public_track_payload(app))


class ApostilleTrackLegacyAPIView(APIView):
    permission_classes = [permissions.AllowAny]

    def get(self, request, reference_number):
        serializer = ApostilleTrackLookupSerializer(data=request.query_params)
        if not serializer.is_valid():
            return api_error(serializer.errors, error_code="VALIDATION_ERROR")
        email = str(serializer.validated_data["email"]).strip().lower()
        from django.db.models import Q

        app = (
            Application.objects.select_related("service", "user")
            .filter(Q(reference_number__iexact=reference_number) | Q(file_number__iexact=reference_number), user__email__iexact=email)
            .first()
        )
        if not app:
            return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        if not is_apostille_application(app):
            return api_error("Apostille application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        return api_success("Apostille application fetched successfully.", _public_track_payload(app))


class ApostillePaymentCreateOrderAPIView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        file_number = str(request.data.get("file_number") or "").strip()
        email = str(request.data.get("email") or "").strip().lower()
        app = _lookup_apostille_by_file_and_email(file_number, email)
        if not app or not is_apostille_application(app):
            return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        if app.application_status not in {"approved", "payment_pending"}:
            return api_error("Payment is not available for this status.", error_code="INVALID_STATE", http_status=status.HTTP_400_BAD_REQUEST)
        fee = quoted_fee_decimal(app)
        if fee is None or fee <= 0:
            return api_error("Quote is not set.", error_code="QUOTE_MISSING", http_status=status.HTTP_400_BAD_REQUEST)
        currency = (app.quote_currency or "GBP").upper()[:3]
        try:
            amount_minor = to_minor_units(fee, currency)
            success_url, cancel_url = build_stripe_return_urls(
                "/track-apostille",
                reference_number=app.file_number or "",
                extra_query={"email": email, "payment_kind": "apostille"},
            )
            order = create_stripe_checkout_session(
                amount_minor=amount_minor,
                currency=currency,
                product_name="FlyOCI Apostille Service",
                metadata={
                    "reference_number": app.file_number or "",
                    "purpose": "apostille_payment",
                    "email": email,
                },
                success_url=success_url,
                cancel_url=cancel_url,
                customer_email=email,
            )
            app.full_payment_order_id = order.get("id") or ""
            app.save(update_fields=["full_payment_order_id", "updated_at"])
        except ValueError as exc:
            return api_error(str(exc), error_code="PAYMENT_CONFIG", http_status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return api_success(
            "Order created.",
            {
                "order_id": order.get("id"),
                "stripe_session_id": order.get("id"),
                "checkout_url": order.get("url"),
                "amount": order.get("amount"),
                "currency": order.get("currency"),
                "publishable_key": getattr(settings, "STRIPE_PUBLISHABLE_KEY", "") or "",
                "key_id": getattr(settings, "STRIPE_PUBLISHABLE_KEY", "") or "",
            },
        )


class ApostillePaymentVerifyAPIView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        file_number = str(request.data.get("file_number") or "").strip()
        email = str(request.data.get("email") or "").strip().lower()
        session_id = str(request.data.get("stripe_session_id") or request.data.get("razorpay_order_id") or "").strip()
        app = _lookup_apostille_by_file_and_email(file_number, email)
        if not app or not is_apostille_application(app):
            return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        try:
            payment_data = verify_stripe_checkout_session(
                session_id,
                expected_reference=app.file_number or "",
                expected_purpose="apostille_payment",
            )
        except ValueError:
            return api_error("Invalid payment session.", error_code="PAYMENT_INVALID", http_status=status.HTTP_400_BAD_REQUEST)
        app.payment_confirmed = True
        app.payment_confirmed_at = timezone.now()
        app.full_payment_id = payment_data["payment_id"]
        app.full_payment_order_id = session_id
        app.full_payment_status = "paid"
        app.full_payment_paid_at = timezone.now()
        append_audit_log(
            app,
            action="apostille_payment_verified",
            actor=f"customer:{email}",
            metadata={"order_id": session_id, "payment_id": payment_data["payment_id"]},
        )
        app.application_status = "final_submission_pending"
        app.current_stage = _apostille_status_to_stage(app.application_status)
        app.kanban_stage = "FORM_FILLING"
        append_audit_log(
            app,
            action="apostille_status_change",
            actor=f"customer:{email}",
            metadata={"from": "payment_pending", "to": "final_submission_pending", "reason": "payment_verified"},
        )
        app.save(
            update_fields=[
                "payment_confirmed",
                "payment_confirmed_at",
                "full_payment_id",
                "full_payment_status",
                "full_payment_paid_at",
                "application_status",
                "current_stage",
                "kanban_stage",
                "audit_logs",
                "updated_at",
            ]
        )
        _notify_apostille_task_stakeholders(
            app,
            subject=f"Apostille payment verified - {app.file_number}",
            message=f"Payment was verified for apostille case {app.file_number}. Final submission is next.",
            event="payment_verified",
            alert_key=f"apostille:{app.file_number}:payment",
            alert_title="Apostille payment verified",
            alert_message=f"Payment was verified for apostille case {app.file_number}. Final submission is next.",
        )
        try:
            send_mail(
                subject=f"Payment received — {app.file_number}",
                message=f"Thank you. Payment for Apostille case {app.file_number} was received.\nPlease complete final submission: {_frontend_base()}/track-apostille",
                from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
                recipient_list=[email],
                fail_silently=not settings.DEBUG,
            )
        except Exception as exc:
            logger.warning("Payment confirmation email failed: %s", exc)

        # Auto-create a processing task now that payment is confirmed.
        from core.views import _ensure_payment_confirmed_processing_task
        _ensure_payment_confirmed_processing_task(app)

        return api_success("Payment verified.", {"status": app.application_status})


class ApostilleFinalSubmissionAPIView(APIView):
    permission_classes = [permissions.AllowAny]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def post(self, request):
        file_number = (request.POST.get("file_number") or request.data.get("file_number") or "").strip()
        email = (request.POST.get("email") or request.data.get("email") or "").strip().lower()
        app = _lookup_apostille_by_file_and_email(file_number, email)
        if not app or not is_apostille_application(app):
            return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        if not payment_verified_for_public(app):
            return api_error("Payment must be verified first.", error_code="PAYMENT_REQUIRED", http_status=status.HTTP_400_BAD_REQUEST)
        app.delivery_name = (request.POST.get("delivery_name") or "").strip()
        app.delivery_address_line1 = (request.POST.get("delivery_address_line1") or "").strip()
        app.delivery_address_line2 = (request.POST.get("delivery_address_line2") or "").strip()
        app.delivery_city = (request.POST.get("delivery_city") or "").strip()
        app.delivery_postcode = (request.POST.get("delivery_postcode") or "").strip()
        app.delivery_country = (request.POST.get("delivery_country") or "").strip()
        app.delivery_special_instructions = (request.POST.get("delivery_special_instructions") or "").strip()
        is_correction_reupload = bool(app.correction_requested_at) or app.current_stage == "correction_requested"
        uploaded_doc_ids: list[int] = []
        for fkey, label in (
            ("supporting_document", "supporting_document"),
            ("identification_document", "identification_document"),
        ):
            up = request.FILES.get(fkey)
            if up:
                saved_doc = save_apostille_document(
                    app,
                    up,
                    label=label,
                    document_type_slug="other",
                    friendly_name=getattr(up, "name", "") or label,
                )
                uploaded_doc_ids.append(saved_doc.id)
        app.final_submission_completed = True
        app.application_status = "processing"
        app.current_stage = _apostille_status_to_stage(app.application_status)
        app.kanban_stage = "REVIEW_PENDING"
        append_audit_log(
            app,
            action="apostille_final_submission",
            actor=f"customer:{email}",
            metadata={
                "delivery_country": app.delivery_country,
                "delivery_name": app.delivery_name,
                "delivery_city": app.delivery_city,
            },
        )
        app.save(
            update_fields=[
                "delivery_name",
                "delivery_address_line1",
                "delivery_address_line2",
                "delivery_city",
                "delivery_postcode",
                "delivery_country",
                "delivery_special_instructions",
                "final_submission_completed",
                "application_status",
                "current_stage",
                "kanban_stage",
                "audit_logs",
                "updated_at",
            ]
        )
        if not is_correction_reupload:
            _notify_apostille_task_stakeholders(
                app,
                subject=f"Apostille final submission completed - {app.file_number}",
                message=f"Final submission details were completed for apostille case {app.file_number}.",
                event="final_submission_completed",
                alert_key=f"apostille:{app.file_number}:final_submission",
                alert_title="Apostille final submission completed",
                alert_message=f"Final submission details were completed for apostille case {app.file_number}.",
            )
        _send_apostille_user_email(
            email,
            subject=f"FlyOCI Apostille - Final submission received ({app.file_number})",
            message=(
                f"Dear {app.user.first_name or 'Customer'},\n\n"
                f"Your Apostille final submission for {app.file_number} was received successfully.\n"
                f"We will review it shortly. You can track your case here: {_frontend_base()}/track-apostille\n"
            ),
        )

        if is_correction_reupload and uploaded_doc_ids:
            _notify_apostille_document_reupload(app, uploaded_doc_ids)

        try:
            sync_workload_tasks_for_stage(
                app,
                stage_after=(app.current_stage or "").strip().lower(),
                status_after=(app.application_status or "").strip().lower(),
                kanban_stage=app.kanban_stage,
                actor=None,
            )
        except Exception:
            logger.exception("sync_workload_tasks_for_stage failed for apostille %s", app.file_number)

        return api_success("Final details saved.", {"status": app.application_status})


class ApostillePublicMessageAPIView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        file_number = str(request.data.get("file_number") or "").strip()
        email = str(request.data.get("email") or "").strip().lower()
        message = str(request.data.get("message") or "").strip()
        if not message:
            return api_error("message is required.", error_code="VALIDATION_ERROR")
        app = _lookup_apostille_by_file_and_email(file_number, email)
        if not app or not is_apostille_application(app):
            return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        from uuid import uuid4

        append_audit_log(
            app,
            action="application_message",
            actor=f"customer:{email}",
            metadata={
                "message_id": str(uuid4()),
                "thread_id": f"application-{app.id}",
                "sender": "customer",
                "message_body": message,
                "subject": "",
                "is_read": False,
            },
        )
        app.save(update_fields=["audit_logs", "updated_at"])
        _notify_apostille_task_stakeholders(
            app,
            subject=f"New apostille customer message - {app.file_number}",
            message=f"A customer message was added for apostille case {app.file_number}.",
            event="customer_message",
            alert_key=f"apostille:{app.file_number}:customer_message",
            alert_title="New apostille customer message",
            alert_message=f"A customer message was added for apostille case {app.file_number}.",
        )
        return api_success("Message sent.", {}, http_status=status.HTTP_201_CREATED)


class AdminApostilleListAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        if not isinstance(request.user, StaffUser):
            return api_error("Access denied.", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)
        qs = Application.objects.select_related("service", "user").filter(service__service_type="apostille").order_by("-created_at")
        st = (request.query_params.get("status") or "").strip()
        if st:
            qs = qs.filter(application_status=st)
        data = []
        for app in qs[:500]:
            data.append(
                {
                    "file_number": app.file_number,
                    "reference_number": app.reference_number,
                    "email": app.user.email,
                    "full_name": f"{app.user.first_name or ''} {app.user.last_name or ''}".strip(),
                    "status": app.application_status,
                    "quoted_fee": str(app.quoted_fee) if app.quoted_fee is not None else None,
                    "created_at": app.application_date.isoformat() if app.application_date else None,
                }
            )
        return api_success("Apostille applications.", {"results": data})


class AdminApostilleDetailAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, file_number):
        if not isinstance(request.user, StaffUser):
            return api_error("Access denied.", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)
        app = _resolve_admin_apostille_application(file_number)
        if not app:
            return api_error("Not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        docs = _admin_document_rows(app)
        return api_success("Detail", _admin_apostille_detail(app, docs))

    def patch(self, request, file_number):
        if not isinstance(request.user, StaffUser):
            return api_error("Access denied.", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)
        app = _resolve_admin_apostille_application(file_number)
        if not app:
            return api_error("Not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        prev_status = app.application_status
        flagged_docs_requested = False
        quoted_fee_updated = False
        normalized_flagged: list[dict] = []
        if "application_status" in request.data:
            app.application_status = str(request.data.get("application_status") or "").strip()
        if "quoted_fee" in request.data and request.data.get("quoted_fee") not in (None, ""):
            try:
                app.quoted_fee = Decimal(str(request.data.get("quoted_fee")))
                app.quote_currency = (app.quote_currency or "GBP").strip() or "GBP"
                quoted_fee_updated = True
            except Exception:
                return api_error("Invalid quoted_fee.", error_code="VALIDATION_ERROR")
        if "review_note" in request.data:
            app.review_note = str(request.data.get("review_note") or "")
        if "internal_admin_notes" in request.data:
            app.internal_admin_notes = str(request.data.get("internal_admin_notes") or "")
        if "flagged_documents" in request.data:
            normalized_flagged = _normalize_flagged_documents_input(request.data.get("flagged_documents") or [])
            app.flagged_documents = normalized_flagged
            flagged_docs_requested = bool(normalized_flagged)
            if normalized_flagged and "application_status" not in request.data:
                app.application_status = "rejected"
        if quoted_fee_updated and app.quoted_fee is not None and app.quoted_fee > 0:
            if not app.payment_confirmed and (app.full_payment_status or "").strip().lower() != "paid":
                app.application_status = "payment_pending"
                app.kanban_stage = "PAYMENT_PENDING"
            app.quote_amount_pence = to_minor_units(app.quoted_fee, app.quote_currency or "GBP")
            app.correction_requested_at = None
        elif app.quoted_fee is not None and (app.application_status or "").strip().lower() in {
            "under_review",
            "approved",
        }:
            if not app.payment_confirmed and (app.full_payment_status or "").strip().lower() != "paid":
                app.application_status = "payment_pending"
                app.kanban_stage = "PAYMENT_PENDING"
            app.quote_amount_pence = to_minor_units(app.quoted_fee, app.quote_currency or "GBP")
        app.current_stage = _apostille_status_to_stage(app.application_status)
        if prev_status != app.application_status:
            append_audit_log(
                app,
                action="apostille_status_change",
                actor=f"staff:{request.user.username}",
                metadata={"from": prev_status, "to": app.application_status},
            )
        if app.current_stage == "correction_requested":
            app.correction_requested_at = timezone.now()
        elif app.correction_requested_at:
            app.correction_requested_at = None
        update_fields = [
            "application_status",
            "current_stage",
            "kanban_stage",
            "correction_requested_at",
            "review_note",
            "internal_admin_notes",
            "quoted_fee",
            "quote_currency",
            "quote_amount_pence",
            "audit_logs",
            "updated_at",
        ]
        if "flagged_documents" in request.data:
            update_fields.append("flagged_documents")
        app.save(update_fields=update_fields)
        sync_workload_tasks_for_stage(
            app,
            stage_after=app.current_stage,
            status_after=app.application_status,
            kanban_stage=app.kanban_stage,
            actor=request.user if isinstance(request.user, StaffUser) else None,
        )
        staff_actor = request.user if isinstance(request.user, StaffUser) else None
        if flagged_docs_requested:
            _handle_apostille_document_request(
                app,
                actor=staff_actor,
                flagged_items=normalized_flagged,
            )
        elif prev_status != app.application_status:
            _notify_apostille_task_stakeholders(
                app,
                subject=f"Apostille status updated - {app.file_number}",
                message=f"Apostille case {app.file_number} changed from {prev_status or 'unknown'} to {app.application_status}.",
                event="status_change",
                alert_key=f"apostille:{app.file_number}:status:{app.application_status}",
                alert_title="Apostille status updated",
                alert_message=f"Apostille case {app.file_number} changed from {prev_status or 'unknown'} to {app.application_status}.",
            )
            if app.current_stage == "correction_requested":
                from core.views import _ensure_correction_reminder_tasks, _normalize_flagged_documents

                flagged = _normalize_flagged_documents(app)
                if flagged:
                    _send_apostille_user_email(
                        app.user.email,
                        subject=f"FlyOCI Apostille - Correction requested ({app.file_number})",
                        message=(
                            f"Dear {app.user.first_name or 'Customer'},\n\n"
                            f"Your Apostille case {app.file_number} requires corrections.\n"
                            f"Please review the case and re-submit the required details from your tracking page: {_frontend_base()}/track-apostille\n"
                        ),
                    )
                    _ensure_correction_reminder_tasks(app)

            if app.current_stage == "payment_pending" and prev_status != app.application_status:
                fee = quoted_fee_decimal(app)
                currency = (app.quote_currency or "GBP").strip() or "GBP"
                if fee is not None:
                    track_url = f"{_frontend_base()}/track-apostille?file={quote(app.file_number or '')}&email={quote(app.user.email or '')}"
                    _send_apostille_user_email(
                        app.user.email,
                        subject=f"FlyOCI Apostille - Payment ready ({app.file_number})",
                        message=(
                            f"Dear {app.user.first_name or 'Customer'},\n\n"
                            f"Your Apostille pre-check for case {app.file_number} has been reviewed.\n"
                            f"Approved fee: {currency} {fee:.2f}\n\n"
                            f"Please complete payment from your tracking page:\n{track_url}\n"
                        ),
                    )

            if app.current_stage == "submitted" and app.application_status in {
                "processing",
                "completed",
                "dispatched",
            }:
                from core.views import _ensure_submitted_monitoring_task
                _ensure_submitted_monitoring_task(app)

        docs = _admin_document_rows(app)
        return api_success("Updated.", _admin_apostille_detail(app, docs))


def _admin_document_rows(app: Application):
    return list(
        Document.objects.filter(application=app).values(
            "id",
            "document_type",
            "document_name",
            "original_filename",
            "verification_status",
            "mime_type",
            "is_encrypted",
            "encryption_algorithm",
        )
    )


def _admin_apostille_detail(app: Application, docs: list) -> dict:
    from core.views import _build_uploaded_requested_overview, _normalize_flagged_documents

    flagged_documents = _normalize_flagged_documents(app)
    fee = quoted_fee_decimal(app)
    amount_due_pence = None
    if not payment_verified_for_public(app) and fee is not None and fee > 0:
        amount_due_pence = to_minor_units(fee, app.quote_currency or "GBP")
    return {
        "file_number": app.file_number,
        "reference_number": app.reference_number,
        "user": {"email": app.user.email, "phone": app.user.phone_number, "first_name": app.user.first_name, "last_name": app.user.last_name},
        "application_status": app.application_status,
        "quoted_fee": str(app.quoted_fee) if app.quoted_fee is not None else None,
        "quote_currency": app.quote_currency,
        "quote_amount_pence": amount_due_pence,
        "amount_due_pence": amount_due_pence,
        "kanban_stage": app.kanban_stage,
        "review_note": app.review_note,
        "internal_admin_notes": app.internal_admin_notes,
        "notes": app.notes,
        "payment_confirmed": app.payment_confirmed,
        "full_payment_order_id": app.full_payment_order_id,
        "full_payment_id": app.full_payment_id,
        "full_payment_status": app.full_payment_status,
        "full_payment_paid_at": app.full_payment_paid_at.isoformat() if app.full_payment_paid_at else None,
        "final_submission_completed": app.final_submission_completed,
        "correction_requested_at": app.correction_requested_at.isoformat() if app.correction_requested_at else None,
        "flagged_documents": flagged_documents,
        "document_overview": _build_uploaded_requested_overview(app),
        "delivery": {
            "delivery_name": app.delivery_name,
            "delivery_address_line1": app.delivery_address_line1,
            "delivery_address_line2": app.delivery_address_line2,
            "delivery_city": app.delivery_city,
            "delivery_postcode": app.delivery_postcode,
            "delivery_country": app.delivery_country,
            "delivery_special_instructions": app.delivery_special_instructions,
        },
        "documents": docs,
        "messages": extract_messages_from_audit_logs(app),
        "audit_logs": app.audit_logs if isinstance(app.audit_logs, list) else [],
    }


class ApostilleCorrectionUploadAPIView(APIView):
    permission_classes = [permissions.AllowAny]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        file_number = (request.POST.get("file_number") or "").strip()
        email = (request.POST.get("email") or "").strip().lower()
        flagged_document_type = (request.POST.get("flagged_document_type") or request.POST.get("document_type") or "").strip()
        flagged_document_name = (request.POST.get("flagged_document_name") or request.POST.get("document_name") or "").strip()
        uploaded = request.FILES.get("document") or request.FILES.get("file")
        app = _lookup_apostille_by_file_and_email(file_number, email)
        if not app or not is_apostille_application(app):
            return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        if not uploaded:
            return api_error("document file is required.", error_code="VALIDATION_ERROR")
        if app.current_stage != "correction_requested" and (app.application_status or "").strip().lower() not in {
            "rejected",
            "correction_requested",
        }:
            return api_error("No correction is pending for this case.", error_code="INVALID_STATE", http_status=status.HTTP_400_BAD_REQUEST)

        from core.views import _all_flagged_documents_reuploaded

        _, matched_documents, _ = _all_flagged_documents_reuploaded(app)
        requested_type = (flagged_document_type or "").strip().lower()
        requested_name = (flagged_document_name or "").strip().lower()
        for matched in matched_documents:
            matched_type = str(matched.get("document_type") or "").strip().lower()
            matched_name = str(matched.get("document_name") or "").strip().lower()
            if (
                (requested_type and matched_type == requested_type)
                or (requested_name and matched_name == requested_name)
            ):
                return api_error(
                    "This document was already uploaded. Upload is not allowed again.",
                    error_code="ALREADY_UPLOADED",
                    http_status=status.HTTP_400_BAD_REQUEST,
                )

        label_slug = (flagged_document_type or "correction").strip().lower().replace(" ", "_")
        display_name = flagged_document_name or label_slug.replace("_", " ").title()
        saved_doc = save_apostille_document(
            app,
            uploaded,
            label=f"correction_{label_slug}",
            document_type_slug=label_slug,
            friendly_name=display_name,
        )
        now_ts = timezone.now()
        app.last_reuploaded_at = now_ts
        append_audit_log(
            app,
            action="apostille_correction_upload",
            actor=f"customer:{email}",
            metadata={
                "document_id": saved_doc.id,
                "document_type": label_slug,
                "document_name": display_name,
            },
        )

        all_reuploaded, _, pending_documents = _all_flagged_documents_reuploaded(app)
        _notify_apostille_document_reupload(app, [saved_doc.id])
        if all_reuploaded:
            if payment_verified_for_public(app):
                app.application_status = "processing"
            else:
                app.application_status = "under_review"
            app.current_stage = _apostille_status_to_stage(app.application_status)
            app.correction_requested_at = None

        app.save(
            update_fields=[
                "last_reuploaded_at",
                "application_status",
                "current_stage",
                "correction_requested_at",
                "audit_logs",
                "updated_at",
            ]
        )
        payload = _public_track_payload(app)
        payload["uploaded_document_id"] = saved_doc.id
        payload["all_corrections_submitted"] = all_reuploaded
        return api_success(
            "Correction uploaded.",
            payload,
            http_status=status.HTTP_201_CREATED,
        )


class AdminApostilleStaffMessageAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        if not isinstance(request.user, StaffUser):
            return api_error("Access denied.", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)
        file_number = str(request.data.get("file_number") or "").strip()
        subject = str(request.data.get("subject") or "FlyOCI update").strip()
        message = str(request.data.get("message") or "").strip()
        if not message:
            return api_error("message is required.", error_code="VALIDATION_ERROR")
        app = Application.objects.select_related("user").filter(file_number__iexact=file_number).first()
        if not app or not is_apostille_application(app):
            return api_error("Not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        from uuid import uuid4

        append_audit_log(
            app,
            action="application_message",
            actor=f"staff:{request.user.username}",
            metadata={
                "message_id": str(uuid4()),
                "thread_id": f"application-{app.id}",
                "sender": "admin",
                "message_body": message,
                "subject": subject,
                "is_read": False,
            },
        )
        app.save(update_fields=["audit_logs", "updated_at"])
        _notify_apostille_task_stakeholders(
            app,
            subject=f"New apostille staff message - {app.file_number}",
            message=f"Staff sent a message on apostille case {app.file_number}.",
            event="staff_message",
            alert_key=f"apostille:{app.file_number}:staff_message",
            alert_title="New apostille staff message",
            alert_message=f"Staff sent a message on apostille case {app.file_number}.",
        )
        track_url = f"{_frontend_base()}/track-apostille"
        try:
            send_mail(
                subject=subject,
                message=f"{message}\n\nTrack your application: {track_url}",
                from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
                recipient_list=[app.user.email],
                fail_silently=not settings.DEBUG,
            )
        except Exception as exc:
            logger.warning("Admin apostille message email failed: %s", exc)
        return api_success("Message recorded and email sent.", {})


class ApostillePublicDocumentDownloadAPIView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        file_number = (request.data.get("file_number") or "").strip()
        email = (request.data.get("email") or "").strip().lower()
        doc_id = request.data.get("document_id")
        if not file_number or not email or not doc_id:
            return api_error("file_number, email, and document_id are required.", error_code="VALIDATION_ERROR")
        try:
            doc_id_int = int(doc_id)
        except (TypeError, ValueError):
            return api_error("document_id must be an integer.", error_code="VALIDATION_ERROR")
        app = _lookup_apostille_by_file_and_email(file_number, email)
        if not app or not is_apostille_application(app):
            return api_error("Case not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        document = Document.objects.filter(id=doc_id_int, application=app).first()
        if not document:
            return api_error("Document not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        return _serve_apostille_document_file(document)


class AdminApostilleDocumentDownloadAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, doc_id):
        if not isinstance(request.user, StaffUser):
            return api_error("Access denied.", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)
        document = Document.objects.select_related("application", "application__service").filter(id=doc_id).first()
        if not document or not is_apostille_application(document.application):
            return api_error("Document not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        return _serve_apostille_document_file(document)
