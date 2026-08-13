"""In-app alerts and email when customers upload documents — one email per case per upload round."""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta

from django.conf import settings
from django.core.cache import cache
from core.services.email_delivery_log_service import send_tracked_email
from django.db.models import Q
from django.utils import timezone

from core.models import AdminAlert, Application, Document, Task
from core.services.task_notification_recipients import (
    admin_ops_notification_targets,
    filter_emails_by_notification_module,
    resolve_task_related_targets,
)

logger = logging.getLogger(__name__)

DOCUMENT_UPLOADED_ALERT_TYPE = "document_uploaded"
STAFF_DOCUMENT_UPLOAD_NOTIFY_ROLES = (
	"admin",
	"case_processor",
	"reviewer",
	"support_agent",
	"ops_manager",
)
BATCH_DEBOUNCE_SECONDS = 60
BATCH_CACHE_TIMEOUT = 600
BATCH_UPLOAD_WINDOW_BUFFER_SECONDS = 120
REVIEW_SLA_HOURS = 24

_pending_batch_timers: dict[int, threading.Timer] = {}
_timer_lock = threading.Lock()


def _batch_cache_key(application_id: int) -> str:
    return f"doc_upload_notify_batch:{application_id}"


def _pending_schedule_cache_key(application_id: int) -> str:
    return f"doc_upload_notify_pending:{application_id}"


def _sent_round_cache_key(application_id: int, round_key: str) -> str:
    return f"doc_upload_notify_sent:{application_id}:{round_key}"


def _format_deadline_label(deadline) -> str:
    if not deadline:
        return ""
    return timezone.localtime(deadline).strftime("%d %b %Y, %H:%M")


def _unique_document_type_labels(documents: list[Document]) -> list[str]:
    seen: set[str] = set()
    labels: list[str] = []
    for doc in documents:
        label = _document_type_label(doc.document_type)
        key = label.lower()
        if key in seen:
            continue
        seen.add(key)
        labels.append(label)
    return labels


def _resolve_review_deadline(application: Application):
    task = (
        Task.objects.filter(
            application_id=application.id,
            task_type="document_review",
            status__in=["new", "in_progress", "blocked"],
        )
        .order_by("-deadline", "-id")
        .first()
    )
    if task and task.deadline:
        return task.deadline
    return timezone.now() + timedelta(hours=REVIEW_SLA_HOURS)


def _resolve_superseded_upload_alerts(application_id: int, keep_key: str, reference: str) -> int:
    """Close older open document-upload alerts for this case so the bell shows one entry."""
    qs = AdminAlert.objects.filter(
        alert_type=DOCUMENT_UPLOADED_ALERT_TYPE,
        status__in=["open", "acknowledged"],
    ).filter(Q(source_reference=reference) | Q(metadata__application_id=application_id)).exclude(key=keep_key)
    count = qs.count()
    if not count:
        return 0
    now_ts = timezone.now()
    qs.update(
        status="resolved",
        resolved_at=now_ts,
        updated_at=now_ts,
        message="Superseded by a consolidated upload notification.",
    )
    return count


def _render_email_html(title: str, body_html: str) -> str:
    from core.email_branding import render_email_html

    return render_email_html(title, body_html, footer_tagline="Admin Console")


def _staff_emails(roles: tuple[str, ...]) -> list[str]:
    return list(
        StaffUser.objects.filter(is_active=True, role__in=roles)
        .exclude(email__isnull=True)
        .exclude(email="")
        .values_list("email", flat=True)
        .distinct()
    )


def _document_type_label(document_type: str) -> str:
    labels = dict(Document.DOCUMENT_TYPES)
    normalized = (document_type or "").strip().lower()
    return labels.get(normalized, normalized.replace("_", " ").title() or "Document")


def _parse_batch_timestamp(value) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value if timezone.is_aware(value) else timezone.make_aware(value)
    from django.utils.dateparse import parse_datetime

    parsed = parse_datetime(str(value))
    if parsed and timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed)
    return parsed


def _collect_documents_for_notification(application: Application, batch: dict) -> list[Document]:
    """
    All customer documents in this upload round (not just the last cached id).
    Uses DB upload timestamps so multi-file uploads always appear in one email.
    """
    now_ts = timezone.now()
    fallback_start = now_ts - timedelta(seconds=BATCH_DEBOUNCE_SECONDS + BATCH_UPLOAD_WINDOW_BUFFER_SECONDS)
    first_queued = _parse_batch_timestamp(batch.get("first_queued_at")) or fallback_start
    is_reupload = bool(batch.get("is_reupload"))
    round_key = str(batch.get("round_key") or "initial")

    if round_key.startswith("audit-submitted"):
        return list(
            Document.objects.filter(application_id=application.id).order_by(
                "document_type", "document_name", "id"
            )
        )

    window_start = min(first_queued, fallback_start) - timedelta(seconds=15)

    if is_reupload and application.correction_resubmitted_at:
        window_start = max(window_start, application.correction_resubmitted_at - timedelta(seconds=15))
    elif is_reupload and application.correction_requested_at:
        window_start = max(window_start, application.correction_requested_at - timedelta(seconds=15))
    elif round_key.startswith("audit-submitted") and application.audit_fee_paid_at:
        window_start = max(window_start, application.audit_fee_paid_at - timedelta(seconds=15))

    cached_ids = [int(doc_id) for doc_id in batch.get("document_ids", []) if doc_id]
    queryset = Document.objects.filter(application_id=application.id)
    if cached_ids:
        queryset = queryset.filter(
            Q(id__in=cached_ids) | Q(upload_date__gte=window_start, upload_date__lte=now_ts + timedelta(seconds=5))
        )
    else:
        queryset = queryset.filter(upload_date__gte=window_start, upload_date__lte=now_ts + timedelta(seconds=5))

    return list(queryset.order_by("document_type", "document_name", "id").distinct())


def _document_display_name(document: Document) -> str:
    doc_label = _document_type_label(document.document_type)
    file_name = (
        (document.document_name or "").strip()
        or (document.original_filename or "").strip()
        or (document.stored_filename or "").strip()
    )
    if file_name and file_name.lower() not in {doc_label.lower(), "document", "other"}:
        return f"{doc_label} — {file_name}"
    return doc_label


def _correction_reference_time(application: Application):
    flagged = getattr(application, "flagged_documents", None) or []
    if flagged:
        for item in flagged:
            if isinstance(item, dict) and item.get("flagged_at"):
                try:
                    from django.utils.dateparse import parse_datetime

                    parsed = parse_datetime(str(item["flagged_at"]))
                    if parsed:
                        return parsed
                except Exception:
                    pass
    return application.updated_at


def _detect_reupload_round(application: Application, documents: list[Document]) -> bool:
    """True only for correction-cycle uploads, not first-time audit uploads."""
    stage = (application.current_stage or "").strip().lower()
    status = (application.application_status or "").strip().lower()

    if stage == "correction_requested" or status == "correction_requested":
        return True

    if status == "reuploaded_pending_review" and application.correction_requested_at:
        return True

    correction_at = application.correction_requested_at
    if correction_at and documents:
        return any(
            doc.upload_date and doc.upload_date > correction_at
            for doc in documents
            if doc.upload_date
        )

    return False


def _upload_round_key(application: Application, *, is_reupload: bool) -> str:
    """One notification round per correction cycle or audit submission (not per file)."""
    if is_reupload:
        if application.correction_resubmitted_at:
            return f"resubmit-{int(application.correction_resubmitted_at.timestamp())}"
        if application.correction_requested_at:
            return f"reupload-{int(application.correction_requested_at.timestamp())}"
        return f"reupload-{int(timezone.now().timestamp())}"

    if application.audit_fee_paid_at:
        stage = (application.current_stage or "").strip().lower()
        if stage in {"audit_pending", "email_confirmed", "registered", "docs_received"}:
            return f"audit-submitted-{int(application.audit_fee_paid_at.timestamp())}"

    return "initial"


def _format_document_list_html(documents: list[Document]) -> str:
    if not documents:
        return "<p><em>No document details available.</em></p>"
    items = "".join(
        f"<li><strong>{_document_display_name(doc)}</strong>"
        f"{f' <span style=\"color:#627D98;\">({doc.verification_status})</span>' if doc.verification_status else ''}"
        f"</li>"
        for doc in documents
    )
    return f"<ul style=\"margin:12px 0;padding-left:20px;\">{items}</ul>"


def _format_document_list_plain(documents: list[Document]) -> str:
    if not documents:
        return "  (none listed)"
    return "\n".join(f"  • {_document_display_name(doc)}" for doc in documents)


def _resolve_notify_staff_id(application_id: int) -> int | None:
    return (
        Task.objects.filter(application_id=application_id, assigned_staff_id__isnull=False)
        .order_by("-updated_at", "-id")
        .values_list("assigned_staff_id", flat=True)
        .first()
    )


def notify_document_upload_batch(application_id: int, generation: int | None = None) -> dict:
    """
    Send one alert + one email listing all documents queued in this upload round.
    When `generation` is omitted, the latest queued batch is sent (multi-file uploads).
    """
    cache_key = _batch_cache_key(application_id)
    batch = cache.get(cache_key)
    if not batch:
        return {"status": "skipped", "reason": "superseded_or_empty"}
    if generation is not None and int(batch.get("generation", 0)) != int(generation):
        return {"status": "skipped", "reason": "superseded_or_empty"}

    application = (
        Application.objects.select_related("user", "service")
        .filter(id=application_id)
        .first()
    )
    if not application:
        cache.delete(cache_key)
        return {"status": "skipped", "reason": "application_not_found"}

    documents = _collect_documents_for_notification(application, batch)
    if not documents:
        cache.delete(cache_key)
        return {"status": "skipped", "reason": "documents_not_found"}

    reference = application.reference_number or f"APP-{application.id}"
    display_file_number = (batch.get("file_number") or reference).strip()
    customer_name = (batch.get("user_name") or "").strip() or "Customer"
    is_reupload = bool(batch.get("is_reupload")) or _detect_reupload_round(application, documents)
    round_key = batch.get("round_key") or _upload_round_key(application, is_reupload=is_reupload)
    sent_key = _sent_round_cache_key(application_id, round_key)
    sent_docs_key = f"{sent_key}:doc_ids"
    current_doc_ids = sorted(doc.id for doc in documents)
    if cache.get(sent_key):
        last_sent_doc_ids = cache.get(sent_docs_key) or []
        if not is_reupload or last_sent_doc_ids == current_doc_ids:
            cache.delete(cache_key)
            cache.delete(_pending_schedule_cache_key(application_id))
            return {"status": "skipped", "reason": "already_sent_for_round"}

    doc_count = len(documents)
    now_ts = timezone.now()
    document_type_labels = _unique_document_type_labels(documents)
    review_deadline = _resolve_review_deadline(application)
    review_deadline_label = _format_deadline_label(review_deadline)
    types_summary = ", ".join(document_type_labels) if document_type_labels else "Documents"

    doc_summaries = [
        {
            "id": doc.id,
            "document_type": doc.document_type,
            "document_type_label": _document_type_label(doc.document_type),
            "document_name": doc.document_name or "",
            "original_filename": doc.original_filename or "",
            "verification_status": doc.verification_status,
            "uploaded_at": doc.upload_date.isoformat() if doc.upload_date else None,
        }
        for doc in documents
    ]

    deadline_note = f" Review deadline: {review_deadline_label}." if review_deadline_label else ""

    if is_reupload:
        email_heading = "Customer re-uploaded documents"
        subject = f"FlyOCI - Documents re-uploaded ({display_file_number})"
        intro = (
            f"{customer_name} re-uploaded {doc_count} document(s) ({types_summary}) "
            f"for {display_file_number} ({reference}).{deadline_note}"
        )
    else:
        email_heading = "Customer uploaded documents"
        subject = f"FlyOCI - Documents uploaded ({display_file_number})"
        intro = (
            f"{customer_name} uploaded {doc_count} document(s) ({types_summary}) "
            f"for {display_file_number} ({reference}).{deadline_note}"
        )

    review_task = None
    stage = (application.current_stage or "").strip().lower()
    status = (application.application_status or "").strip().lower()
    partial_reupload = is_reupload and stage == "correction_requested" and status == "correction_requested"
    if not partial_reupload:
        try:
            from core.services.review_task_service import ensure_document_review_task

            review_task = ensure_document_review_task(
                application.id,
                upload_round=round_key,
                is_reupload=is_reupload,
            )
        except Exception as exc:
            logger.warning(
                "Failed to ensure document review task for %s: %s",
                reference,
                exc,
            )

        # Paid cases waiting on upload: close await-docs tasks once documents arrive.
        try:
            from core.views import _complete_open_tasks_matching, _ensure_payment_confirmed_processing_task

            _complete_open_tasks_matching(
                application,
                reason="Auto-completed: customer uploaded documents.",
                description_contains="[auto_task:payment-await-docs:",
            )
            # If paid and docs present, align kanban / form-filling after review path.
            is_paid = bool(getattr(application, "payment_confirmed", False)) or (
                (getattr(application, "full_payment_status", "") or "").strip().lower() == "paid"
            )
            if is_paid:
                _ensure_payment_confirmed_processing_task(application)
        except Exception as exc:
            logger.warning("Failed to sync post-upload processing tasks for %s: %s", reference, exc)

    notify_targets = (
        resolve_task_related_targets(application.id, prefer_task=review_task)
        if review_task is not None
        else admin_ops_notification_targets()
    )
    recipients = filter_emails_by_notification_module(
        list(notify_targets.get("emails") or []),
        "document_uploads",
    )

    emailed = 0
    if recipients:
        from core.email_branding import get_frontend_base_url

        frontend_base = get_frontend_base_url()
        plain = (
            f"{intro}\n\n"
            f"Reference: {reference}\n"
            f"File number: {display_file_number}\n"
            f"Document types: {types_summary}\n"
            + (f"Review deadline: {review_deadline_label}\n" if review_deadline_label else "")
            + f"\nDocuments ({doc_count}):\n{_format_document_list_plain(documents)}\n\n"
            f"A review task is in Workload (unassigned). Assign from: {frontend_base}/admin/workload"
        )
        html = _render_email_html(
            email_heading,
            (
                f"<p>{intro}</p>"
                f"<p><strong>Reference:</strong> {reference}<br/>"
                f"<strong>File number:</strong> {display_file_number}<br/>"
                f"<strong>Document types:</strong> {types_summary}"
                + (f"<br/><strong>Review deadline:</strong> {review_deadline_label}" if review_deadline_label else "")
                + "</p>"
                f"<p><strong>Documents in this upload ({doc_count}):</strong></p>"
                f"{_format_document_list_html(documents)}"
                f'<p><a href="{frontend_base}/admin/workload">Open Workload</a></p>'
            ),
        )
        try:
            emailed = send_tracked_email(
                subject=subject,
                message=plain,
                recipient_list=recipients,
                html_message=html,
                recipient_type="staff",
                context_label="document_reuploaded" if is_reupload else "document_uploaded",
                application_reference=reference,
                triggered_by="system",
                fail_silently=not settings.DEBUG,
            )
        except Exception as exc:
            logger.warning(
                "Document upload batch notification email failed for %s: %s",
                reference,
                exc,
            )

    cache.delete(cache_key)
    cache.delete(_pending_schedule_cache_key(application_id))
    cache.set(sent_key, True, timeout=86400 * 7)
    cache.set(sent_docs_key, current_doc_ids, timeout=86400 * 7)
    return {
        "status": "ok",
        "task_id": getattr(review_task, "id", None),
        "emailed": emailed,
        "reference": reference,
        "document_count": doc_count,
        "is_reupload": is_reupload,
    }


def _run_debounced_batch_notification(application_id: int) -> None:
    """Send the latest queued batch after debounce."""
    try:
        notify_document_upload_batch(application_id, None)
    except Exception as exc:
        logger.warning("Debounced document upload batch notification failed: %s", exc)


def _schedule_inprocess_debounce(application_id: int) -> None:
    def _fire() -> None:
        with _timer_lock:
            _pending_batch_timers.pop(application_id, None)
        _run_debounced_batch_notification(application_id)

    with _timer_lock:
        existing = _pending_batch_timers.pop(application_id, None)
        if existing:
            existing.cancel()
        timer = threading.Timer(BATCH_DEBOUNCE_SECONDS, _fire)
        timer.daemon = True
        _pending_batch_timers[application_id] = timer
        timer.start()


def _schedule_batch_notification(application_id: int, generation: int) -> None:
    """Debounce in-process; each new upload resets the timer so one email lists every file."""
    _schedule_inprocess_debounce(application_id)


def queue_document_upload_notification(
    *,
    application_id: int,
    document_id: int | None = None,
    document_ids: list[int] | None = None,
    document_type: str = "",
    user_name: str,
    file_number: str,
    is_reupload: bool | None = None,
) -> None:
    """
    Queue documents for a single batched email per case (debounced).
    Multiple uploads within ~60s are combined into one notification.
    """
    ids_to_add: list[int] = []
    if document_ids:
        ids_to_add.extend(int(doc_id) for doc_id in document_ids if doc_id)
    if document_id:
        ids_to_add.append(int(document_id))
    if not ids_to_add:
        return

    cache_key = _batch_cache_key(application_id)
    batch = cache.get(cache_key) or {
        "document_ids": [],
        "user_name": user_name,
        "file_number": file_number,
        "is_reupload": False,
        "round_key": None,
        "generation": 0,
    }

    existing_ids = [int(doc_id) for doc_id in batch.get("document_ids", [])]
    for doc_id in ids_to_add:
        if doc_id not in existing_ids:
            existing_ids.append(doc_id)
    batch["document_ids"] = existing_ids
    batch["user_name"] = user_name or batch.get("user_name") or ""
    batch["file_number"] = file_number or batch.get("file_number") or ""

    if is_reupload is True:
        batch["is_reupload"] = True
    elif is_reupload is False:
        batch["is_reupload"] = False

    application = Application.objects.filter(id=application_id).only(
        "id",
        "current_stage",
        "application_status",
        "last_reuploaded_at",
        "correction_resubmitted_at",
        "correction_requested_at",
        "audit_fee_paid_at",
        "flagged_documents",
        "updated_at",
    ).first()
    if application and batch.get("round_key") is None:
        if batch.get("is_reupload") is True:
            reupload = True
        elif batch.get("is_reupload") is False:
            reupload = False
        else:
            reupload = _detect_reupload_round(
                application,
                list(Document.objects.filter(id__in=existing_ids, application_id=application_id)),
            )
            batch["is_reupload"] = reupload
        batch["round_key"] = _upload_round_key(application, is_reupload=bool(batch.get("is_reupload")))

    now_iso = timezone.now().isoformat()
    if not batch.get("first_queued_at"):
        batch["first_queued_at"] = now_iso
    batch["last_queued_at"] = now_iso
    batch["generation"] = int(batch.get("generation", 0)) + 1
    generation = batch["generation"]
    cache.set(cache_key, batch, timeout=BATCH_CACHE_TIMEOUT)

    pending_key = _pending_schedule_cache_key(application_id)
    cache.set(pending_key, generation, timeout=BATCH_DEBOUNCE_SECONDS + BATCH_UPLOAD_WINDOW_BUFFER_SECONDS)

    # Every new file resets the debounce timer — one email after uploads stop.
    _schedule_batch_notification(application_id, generation)


def flush_document_upload_notification(
    *,
    application_id: int,
    document_ids: list[int] | None = None,
    user_name: str = "",
    file_number: str = "",
    is_reupload: bool = True,
) -> dict:
    """Send the batched notification immediately (e.g. on resubmit-for-review)."""
    if document_ids:
        queue_document_upload_notification(
            application_id=application_id,
            document_ids=document_ids,
            user_name=user_name,
            file_number=file_number,
            is_reupload=is_reupload,
        )

    cache_key = _batch_cache_key(application_id)
    pending_key = _pending_schedule_cache_key(application_id)
    batch = cache.get(cache_key)
    if not batch:
        return {"status": "skipped", "reason": "no_pending_batch"}

    with _timer_lock:
        pending_timer = _pending_batch_timers.pop(application_id, None)
        if pending_timer:
            pending_timer.cancel()
    cache.delete(pending_key)

    return notify_document_upload_batch(application_id, None)


# Backward-compatible alias used by older task name
def notify_document_upload(
    *,
    application_id: int,
    document_id: int,
    document_type: str,
    user_name: str,
    file_number: str,
) -> dict:
    queue_document_upload_notification(
        application_id=application_id,
        document_id=document_id,
        document_type=document_type,
        user_name=user_name,
        file_number=file_number,
    )
    return {"status": "queued", "document_id": document_id}
