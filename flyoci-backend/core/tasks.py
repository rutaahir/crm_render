"""Celery tasks for scheduled backend jobs."""

from __future__ import annotations

import logging

try:
    from celery import shared_task
except Exception:  # pragma: no cover - keeps runtime safe if Celery isn't installed
    def shared_task(*_args, **_kwargs):
        def _decorator(fn):
            return fn

        return _decorator

from core.accuracy import save_daily_accuracy_snapshots
from core.services.document_upload_notification_service import (
    notify_document_upload,
    notify_document_upload_batch,
)
from core.services.lead_service import scan_follow_up_alerts, scan_unconverted_leads
from core.services.passport_quote_service import expire_passport_quotes
from core.services.security_service import scan_idle_staff
from core.services.staff_leave_express_alert_service import scan_staff_on_leave_with_express_tickets
from core.services.service_reminder_service import run_service_reminders
from core.services.admin_pending_action_reminder_service import run_admin_pending_action_reminders

logger = logging.getLogger(__name__)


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


@shared_task(name="core.run_leave_express_check_task")
def run_leave_express_check_task() -> dict:
    """Alert admin when staff on leave still hold open express tickets."""
    return _run_task(
        "run_leave_express_check_task",
        lambda: {"results": scan_staff_on_leave_with_express_tickets()},
    )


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
def notify_document_upload_task(
    application_id: int,
    document_id: int,
    document_type: str,
    user_name: str,
    file_number: str,
) -> dict:
    """Queue a document for batched upload notification (one email per case per round)."""
    def _runner() -> dict:
        return notify_document_upload(
            application_id=application_id,
            document_id=document_id,
            document_type=document_type,
            user_name=user_name,
            file_number=file_number,
        )

    return _run_task("notify_document_upload_task", _runner)


@shared_task(name="core.notify_document_upload_batch_task")
def notify_document_upload_batch_task(application_id: int, generation: int | None = None) -> dict:
    """Send one email listing all documents uploaded in the same debounced window."""
    def _runner() -> dict:
        return notify_document_upload_batch(application_id, generation)

    return _run_task("notify_document_upload_batch_task", _runner)


@shared_task(name="core.run_service_reminders_task")
def run_service_reminders_task() -> dict:
    """Send due service reminders once per application."""
    return _run_task("run_service_reminders_task", run_service_reminders)


@shared_task(name="core.run_admin_pending_action_reminders_task")
def run_admin_pending_action_reminders_task() -> dict:
    """Re-notify admins every 2 days for unfinished approvals and required actions."""
    return _run_task("run_admin_pending_action_reminders_task", run_admin_pending_action_reminders)
