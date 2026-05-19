"""Celery tasks for scheduled backend jobs."""

from __future__ import annotations

import logging
from datetime import timedelta

try:
    from celery import shared_task
except Exception:  # pragma: no cover - keeps runtime safe if Celery isn't installed
    def shared_task(*_args, **_kwargs):
        def _decorator(fn):
            return fn

        return _decorator

from core.accuracy import save_daily_accuracy_snapshots
from core.services.lead_service import scan_follow_up_alerts, scan_unconverted_leads
from core.services.passport_quote_service import expire_passport_quotes
from core.services.security_service import scan_idle_staff

logger = logging.getLogger(__name__)

DOCUMENT_UPLOAD_NOTIFICATION_WINDOW_MINUTES = 5


def _run_task(task_name: str, runner) -> dict:
    """Execute a scheduled job and keep the worker alive if it fails."""
    try:
        return runner()
    except Exception:
        logger.exception("Scheduled task failed: %s", task_name)
        return {"status": "failed", "task": task_name}


@shared_task(name="core.generate_all_snapshots_task")
def generate_all_snapshots_task() -> dict:
    """Generate the daily accuracy snapshots."""
    def _runner() -> dict:
        snapshots = save_daily_accuracy_snapshots(snapshot_day=None)
        return {"snapshots_saved": len(snapshots)}

    return _run_task("generate_all_snapshots_task", _runner)


@shared_task(name="core.run_idle_check_task")
def run_idle_check_task() -> dict:
    """Scan staff accounts for inactivity and create idle alerts."""
    return _run_task("run_idle_check_task", lambda: {"results": scan_idle_staff()})


@shared_task(name="core.run_followup_check_task")
def run_followup_check_task() -> dict:
    """Scan applications for follow-up alerts after customer inactivity."""
    return _run_task("run_followup_check_task", lambda: {"results": scan_follow_up_alerts()})


@shared_task(name="core.run_lead_check_task")
def run_lead_check_task() -> dict:
    """Scan lead conversions and return a placeholder result for Beat coverage."""
    return _run_task("run_lead_check_task", lambda: {"results": scan_unconverted_leads()})


@shared_task(name="core.recalculate_staff_accuracy_daily")
def recalculate_staff_accuracy_daily() -> dict:
    """Backward-compatible alias for the daily accuracy snapshot job."""
    return generate_all_snapshots_task()


@shared_task(name="core.expire_passport_quotes_task")
def expire_passport_quotes_task() -> dict:
    """Expire quoted passport renewal applications past their validity window."""
    return _run_task("expire_passport_quotes_task", expire_passport_quotes)


@shared_task(name="core.refresh_system_alerts_task")
def refresh_system_alerts_task() -> dict:
    """Refresh SLA/payment/correction alerts and customer reminder escalations."""
    def _runner() -> dict:
        from core.views import _refresh_system_admin_alerts  # Imported lazily to avoid circular startup issues.

        _refresh_system_admin_alerts()
        return {"status": "ok"}

    return _run_task("refresh_system_alerts_task", _runner)


@shared_task(name="core.notify_document_upload_task")
def notify_document_upload_task(application_id: int, document_id: int, document_type: str, user_name: str, file_number: str) -> dict:
    """Notify admin/staff when a customer uploads one or more documents.

    Upload screens can submit multiple files as separate API calls.  Grouping by
    application and a short time window keeps the admin alert current while only
    sending one email for the customer's upload action.
    """
    def _runner() -> dict:
        from django.conf import settings
        from django.core.mail import send_mail
        from django.utils import timezone
        from core.models import AdminAlert, Application, Document, StaffUser, Task
        
        try:
            application = Application.objects.select_related("user").get(id=application_id)
            document = Document.objects.get(id=document_id, application_id=application_id)
        except (Application.DoesNotExist, Document.DoesNotExist):
            return {"status": "failed", "reason": "Application or document not found"}

        now_ts = timezone.now()
        window_start = now_ts - timedelta(
            minutes=now_ts.minute % DOCUMENT_UPLOAD_NOTIFICATION_WINDOW_MINUTES,
            seconds=now_ts.second,
            microseconds=now_ts.microsecond,
        )
        alert_key = f"doc-upload:{application_id}:{window_start.strftime('%Y%m%d%H%M')}"
        uploaded_label = document.document_name or document.original_filename or document_type or document.document_type
        case_number = file_number or application.file_number or application.reference_number
        title = "Case documents uploaded"
        message = (
            f"{user_name} uploaded document(s) for file #{case_number}. "
            f"Application: {application.reference_number}"
        )
        assignee_task = (
            Task.objects.filter(application_id=application_id, assigned_staff__isnull=False)
            .select_related("assigned_staff")
            .order_by("-updated_at", "-id")
            .first()
        )
        assignee = assignee_task.assigned_staff if assignee_task and assignee_task.assigned_staff and assignee_task.assigned_staff.is_active else None
        notify_roles = [assignee.role] if assignee and assignee.role else ["admin", "ops_manager"]

        alert, created = AdminAlert.objects.get_or_create(
            key=alert_key,
            defaults={
                "alert_type": "system",
                "severity": "medium",
                "status": "open",
                "title": title,
                "message": message,
                "source_reference": application.reference_number,
                "metadata": {
                    "application_id": application_id,
                    "document_ids": [document_id],
                    "documents": [
                        {
                            "id": document_id,
                            "document_type": document_type or document.document_type,
                            "document_name": uploaded_label,
                        }
                    ],
                    "user_name": user_name,
                    "file_number": case_number,
                    "upload_date": now_ts.isoformat(),
                    "notify_roles": notify_roles,
                    "assigned_staff_id": assignee.id if assignee else None,
                },
                "first_seen_at": now_ts,
                "last_seen_at": now_ts,
            },
        )

        if not created:
            metadata = alert.metadata if isinstance(alert.metadata, dict) else {}
            document_ids = list(metadata.get("document_ids") or [])
            documents = list(metadata.get("documents") or [])
            if document_id not in document_ids:
                document_ids.append(document_id)
                documents.append(
                    {
                        "id": document_id,
                        "document_type": document_type or document.document_type,
                        "document_name": uploaded_label,
                    }
                )

            metadata.update(
                {
                    "application_id": application_id,
                    "document_ids": document_ids,
                    "documents": documents,
                    "user_name": user_name,
                    "file_number": case_number,
                    "last_upload_date": now_ts.isoformat(),
                    "notify_roles": notify_roles,
                    "assigned_staff_id": assignee.id if assignee else None,
                }
            )
            alert.status = "open"
            alert.title = title
            alert.message = message
            alert.metadata = metadata
            alert.last_seen_at = now_ts
            alert.occurrences = max(alert.occurrences or 0, len(document_ids))
            alert.acknowledged_at = None
            alert.resolved_at = None
            alert.resolved_by = None
            alert.save(
                update_fields=[
                    "status",
                    "title",
                    "message",
                    "metadata",
                    "last_seen_at",
                    "occurrences",
                    "acknowledged_at",
                    "resolved_at",
                    "resolved_by",
                    "updated_at",
                ]
            )

        if created:
            recipients = [assignee.email] if assignee and assignee.email else []

            if not recipients:
                recipients = list(
                    StaffUser.objects.filter(is_active=True, role="admin")
                    .exclude(email__isnull=True)
                    .exclude(email="")
                    .values_list("email", flat=True)
                )
            if not recipients:
                recipients = list(
                    StaffUser.objects.filter(is_active=True, role="ops_manager")
                    .exclude(email__isnull=True)
                    .exclude(email="")
                    .values_list("email", flat=True)
                )
            if not recipients:
                fallback = (getattr(settings, "DEFAULT_OPS_EMAIL", "") or "").strip()
                if fallback:
                    recipients = [fallback]

            if recipients:
                try:
                    send_mail(
                        subject=f"FlyOCI - Case Documents Uploaded ({case_number})",
                        message=(
                            f"User: {user_name}\n"
                            f"File number: {case_number}\n"
                            f"Reference number: {application.reference_number}\n"
                            "Document(s) uploaded by the customer. Please review the case documents."
                        ),
                        from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
                        recipient_list=recipients,
                        fail_silently=not settings.DEBUG,
                    )
                except Exception as exc:
                    logger.warning("Failed to send document upload email for %s: %s", application.reference_number, exc)

        logger.info("Document upload alert updated for file #%s: %s", case_number, document_type)
        return {"status": "ok", "alert_id": alert.id, "email_sent": created, "message": message}
    
    return _run_task("notify_document_upload_task", _runner)
