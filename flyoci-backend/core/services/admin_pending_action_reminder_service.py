"""Remind admins every N days until pending actions (approvals, reviews) are complete."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from django.conf import settings
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.html import escape

from core.email_branding import get_frontend_base_url, render_email_html
from core.models import AdminAlert, DocumentDeletionRequest, Task
from core.services.email_delivery_log_service import send_tracked_email
from core.services.task_notification_recipients import admin_ops_notification_targets

logger = logging.getLogger(__name__)

REMINDER_INTERVAL_DAYS = 2
PENDING_TASK_STATUSES = ("new", "in_progress", "blocked")
# Alert types that represent staff action still required (not informational).
ACTIONABLE_ALERT_TYPES = frozenset({"form_review_pending", "submission_ready"})
CTA_BY_ALERT_TYPE = {
    "form_review_pending": "/admin/workload",
    "submission_ready": "/admin/workload",
    "follow_up_required": "/admin/docs",
}


def _parse_iso_dt(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if timezone.is_aware(value) else timezone.make_aware(value)
    if not value or not isinstance(value, str):
        return None
    parsed = parse_datetime(value.strip())
    if not parsed:
        return None
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed)
    return parsed


def _is_due(anchor: datetime | None, *, now: datetime, interval: timedelta) -> bool:
    if not anchor:
        return True
    return (now - anchor) >= interval


def _stamp_alert_emailed(alert: AdminAlert, *, now: datetime) -> None:
    metadata = dict(alert.metadata or {})
    metadata["action_reminder"] = True
    metadata["last_staff_emailed_at"] = now.isoformat()
    alert.metadata = metadata
    alert.last_seen_at = now
    alert.occurrences = (alert.occurrences or 0) + 1
    if alert.status == "resolved":
        alert.status = "open"
        alert.acknowledged_at = None
        alert.resolved_at = None
        alert.resolved_by = None
    alert.save(
        update_fields=[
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


def _resolve_alert(alert: AdminAlert, *, now: datetime) -> None:
    if alert.status in {"resolved", "dismissed"}:
        return
    alert.status = "resolved"
    alert.resolved_at = now
    alert.last_seen_at = now
    alert.save(update_fields=["status", "resolved_at", "last_seen_at", "updated_at"])


def resolve_task_action_alerts(task: Task) -> int:
    """Resolve form-review / submission pending-action alerts once the task is done."""
    task_type = (task.task_type or "").strip().lower()
    keys: list[str] = []
    if task_type == "form_review":
        keys.append(f"form-review-pending:task:{task.id}")
    elif task_type == "submission":
        keys.append(f"submission-ready:task:{task.id}")
    else:
        return 0

    now = timezone.now()
    updated = 0
    for alert in AdminAlert.objects.filter(key__in=keys, status__in=["open", "acknowledged"]):
        _resolve_alert(alert, now=now)
        updated += 1
    return updated


def _alert_still_actionable(alert: AdminAlert) -> bool:
    metadata = alert.metadata or {}
    key = (alert.key or "").strip()

    if key.startswith("doc_deletion_request:"):
        request_id = metadata.get("deletion_request_id")
        if request_id is None:
            try:
                request_id = int(key.split(":", 1)[1])
            except (TypeError, ValueError):
                return False
        return DocumentDeletionRequest.objects.filter(
            id=request_id,
            status=DocumentDeletionRequest.STATUS_PENDING,
        ).exists()

    task_id = metadata.get("task_id")
    if task_id is not None:
        return Task.objects.filter(id=task_id, status__in=PENDING_TASK_STATUSES).exists()

    # Unknown actionable alert — keep reminding until manually resolved.
    return True


def _cta_for_alert(alert: AdminAlert) -> tuple[str, str]:
    path = CTA_BY_ALERT_TYPE.get(alert.alert_type, "/admin/alerts")
    metadata = alert.metadata or {}
    if metadata.get("deletion_request_id") or (alert.key or "").startswith("doc_deletion_request:"):
        path = "/admin/docs"
    label = "Open Admin Console"
    if path.endswith("/docs"):
        label = "Open Documents"
    elif path.endswith("/workload"):
        label = "Open Workload"
    elif path.endswith("/alerts"):
        label = "Open Alerts"
    return f"{get_frontend_base_url()}{path}", label


def _send_alert_reminder_email(alert: AdminAlert) -> int:
    targets = admin_ops_notification_targets()
    recipients = targets.get("emails") or []
    if not recipients:
        logger.warning("No admin/ops emails for pending-action reminder alert %s", alert.id)
        return 0

    cta_url, cta_label = _cta_for_alert(alert)
    title = (alert.title or "Pending admin action").strip()
    message = (alert.message or "An admin action is still waiting.").strip()
    reference = (alert.source_reference or "").strip() or "—"

    plain = (
        "Reminder: an admin action is still pending and needs your attention.\n\n"
        f"Title: {title}\n"
        f"Reference: {reference}\n"
        f"Details: {message}\n\n"
        f"{cta_label}: {cta_url}"
    )
    html = render_email_html(
        f"Reminder: {title}",
        (
            "<p>This admin action is still pending. Please complete it when you can.</p>"
            f"<p><strong>Title:</strong> {escape(title)}<br/>"
            f"<strong>Reference:</strong> {escape(reference)}<br/>"
            f"<strong>Details:</strong> {escape(message)}</p>"
        ),
        cta_label=cta_label,
        cta_url=cta_url,
        footer_tagline="Admin Console",
    )
    try:
        return send_tracked_email(
            subject=f"FlyOCI — Reminder: {title}" + (f" ({reference})" if reference != "—" else ""),
            message=plain,
            recipient_list=recipients,
            html_message=html,
            recipient_type="staff",
            context_label="admin_pending_action_reminder",
            application_reference=reference if reference != "—" else "",
            triggered_by="system",
            fail_silently=not settings.DEBUG,
        )
    except Exception:
        logger.exception("Failed to send pending-action reminder for alert %s", alert.id)
        return 0


def _remind_pending_document_deletions(*, now: datetime, interval: timedelta) -> dict:
    from core.document_deletion_api import notify_staff_document_deletion_requested

    reminded = 0
    skipped = 0
    qs = DocumentDeletionRequest.objects.filter(
        status=DocumentDeletionRequest.STATUS_PENDING,
    ).select_related("application", "user")

    for row in qs.iterator():
        anchor = row.last_staff_notified_at or row.requested_at
        if not _is_due(anchor, now=now, interval=interval):
            skipped += 1
            continue
        try:
            notify_staff_document_deletion_requested(row, is_reminder=True)
            reminded += 1
        except Exception:
            logger.exception("Document deletion reminder failed for request %s", row.id)

    return {"reminded": reminded, "skipped": skipped, "scanned": reminded + skipped}


def _remind_actionable_alerts(*, now: datetime, interval: timedelta) -> dict:
    reminded = 0
    skipped = 0
    resolved = 0

    # Avoid JSONField key lookups (MySQL quirks); filter in Python instead.
    qs = AdminAlert.objects.filter(status__in=["open", "acknowledged"]).order_by("id")

    for alert in qs.iterator():
        metadata = alert.metadata or {}
        is_actionable = alert.alert_type in ACTIONABLE_ALERT_TYPES or bool(
            metadata.get("action_reminder")
        )
        if not is_actionable:
            continue

        if not _alert_still_actionable(alert):
            _resolve_alert(alert, now=now)
            resolved += 1
            continue

        # Doc-deletion alerts are handled by the dedicated scanner (richer email).
        if (alert.key or "").startswith("doc_deletion_request:"):
            skipped += 1
            continue

        last_emailed = _parse_iso_dt(metadata.get("last_staff_emailed_at"))
        anchor = last_emailed or alert.first_seen_at or alert.created_at
        if not _is_due(anchor, now=now, interval=interval):
            skipped += 1
            continue

        emailed = _send_alert_reminder_email(alert)
        _stamp_alert_emailed(alert, now=now)
        if emailed:
            reminded += 1
        else:
            skipped += 1

    return {
        "reminded": reminded,
        "skipped": skipped,
        "resolved_stale": resolved,
        "scanned": reminded + skipped + resolved,
    }


def run_admin_pending_action_reminders(
    *,
    interval_days: int | None = None,
) -> dict:
    """
    Re-notify admin/ops for unfinished actions every `interval_days` (default 2)
    until the underlying request/task is completed.
    """
    days = interval_days if interval_days is not None else REMINDER_INTERVAL_DAYS
    interval = timedelta(days=max(1, int(days)))
    now = timezone.now()

    doc_result = _remind_pending_document_deletions(now=now, interval=interval)
    alert_result = _remind_actionable_alerts(now=now, interval=interval)

    return {
        "status": "ok",
        "interval_days": days,
        "document_deletion": doc_result,
        "action_alerts": alert_result,
        "reminded_total": int(doc_result.get("reminded") or 0) + int(alert_result.get("reminded") or 0),
    }
