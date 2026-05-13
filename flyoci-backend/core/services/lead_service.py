"""Lead and application notification helpers."""

from __future__ import annotations

import logging
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from core.models import AdminAlert, Application

logger = logging.getLogger(__name__)
FOLLOW_UP_ALERT_PREFIX = "follow-up:"
LEAD_CONVERTED_ALERT_PREFIX = "lead-converted:"
UNCONVERTED_ALERT_PREFIX = "lead-unconverted:"
FOLLOW_UP_STATUSES = {
    "correction_requested",
    "payment_pending",
    "paid",
    "initial_review",
    "under_review",
    "final_submission_pending",
    "processing",
}
FOLLOW_UP_IDLE_HOURS = 48
UNCONVERTED_LEAD_HOURS = 6


def _upsert_follow_up_alert(application: Application, hours_waiting: int) -> AdminAlert:
    """Create or update a no-response follow-up alert."""
    key = f"{FOLLOW_UP_ALERT_PREFIX}{application.reference_number}"
    alert, created = AdminAlert.objects.get_or_create(
        key=key,
        defaults={
            "alert_type": "follow_up_required",
            "severity": "medium",
            "status": "open",
            "title": "Follow-up required",
            "message": f"No customer response for {hours_waiting} hours.",
            "source_reference": application.reference_number,
            "metadata": {"reference_number": application.reference_number, "hours_waiting": hours_waiting},
            "occurrences": 1,
            "first_seen_at": timezone.now(),
            "last_seen_at": timezone.now(),
        },
    )
    if not created:
        alert.message = f"No customer response for {hours_waiting} hours."
        alert.metadata = {"reference_number": application.reference_number, "hours_waiting": hours_waiting}
        alert.status = "open"
        alert.last_seen_at = timezone.now()
        alert.occurrences = (alert.occurrences or 0) + 1
        alert.save(update_fields=["message", "metadata", "status", "last_seen_at", "occurrences", "updated_at"])
    return alert


def _resolve_follow_up_alert(reference_number: str) -> None:
    """Resolve a follow-up alert once customer activity resumes."""
    AdminAlert.objects.filter(key=f"{FOLLOW_UP_ALERT_PREFIX}{reference_number}").update(status="resolved", resolved_at=timezone.now(), last_seen_at=timezone.now())


def scan_follow_up_alerts() -> list[dict[str, object]]:
    """Scan applications for 48-hour no-response follow-up alerts."""
    results: list[dict[str, object]] = []
    cutoff = timezone.now() - timedelta(hours=FOLLOW_UP_IDLE_HOURS)
    applications = Application.objects.filter(Q(current_stage__in=list(FOLLOW_UP_STATUSES)) | Q(application_status__in=list(FOLLOW_UP_STATUSES)))
    for application in applications:
        try:
            last_touch = getattr(application, "updated_at", None) or getattr(application, "created_at", None)
            if not last_touch:
                continue
            hours_waiting = max(int((timezone.now() - last_touch).total_seconds() // 3600), 0)
            if last_touch <= cutoff:
                _upsert_follow_up_alert(application, hours_waiting)
                results.append({"reference_number": application.reference_number, "hours_waiting": hours_waiting})
            else:
                _resolve_follow_up_alert(application.reference_number)
        except Exception:
            logger.exception("Failed follow-up scan for application: %s", getattr(application, "id", None))
    return results


def notify_lead_converted(*, application: Application, processed_by) -> AdminAlert | None:
    """Create an in-console lead-converted notification for the admin audience."""
    if not application or not application.reference_number:
        return None
    key = f"{LEAD_CONVERTED_ALERT_PREFIX}{application.reference_number}"
    service_type = getattr(application.service, "service_name", None) or getattr(application.service, "service_type", None) or "Service"
    message = f"Lead converted: {application.reference_number} {service_type} — Payment received. Ready for assignment."
    alert, created = AdminAlert.objects.get_or_create(
        key=key,
        defaults={
            "alert_type": "lead_converted",
            "severity": "medium",
            "status": "open",
            "title": "Lead converted",
            "message": message,
            "source_reference": application.reference_number,
            "metadata": {
                "reference_number": application.reference_number,
                "service_type": service_type,
                "processed_by": getattr(processed_by, "username", ""),
            },
            "occurrences": 1,
            "first_seen_at": timezone.now(),
            "last_seen_at": timezone.now(),
        },
    )
    if not created:
        alert.message = message
        alert.metadata = {
            "reference_number": application.reference_number,
            "service_type": service_type,
            "processed_by": getattr(processed_by, "username", ""),
        }
        alert.status = "open"
        alert.last_seen_at = timezone.now()
        alert.occurrences = (alert.occurrences or 0) + 1
        alert.save(update_fields=["message", "metadata", "status", "last_seen_at", "occurrences", "updated_at"])
    return alert


def scan_unconverted_leads() -> list[dict[str, object]]:
    """Create or refresh alerts for leads that are still not converted."""
    results: list[dict[str, object]] = []
    cutoff = timezone.now() - timedelta(hours=UNCONVERTED_LEAD_HOURS)
    applications = Application.objects.filter(current_stage__in=["registered", "email_confirmed"]).exclude(application_status="paid")
    for application in applications:
        try:
            created_at = getattr(application, "created_at", None)
            if not created_at or created_at > cutoff:
                continue
            key = f"{UNCONVERTED_ALERT_PREFIX}{application.reference_number}"
            hours_waiting = max(int((timezone.now() - created_at).total_seconds() // 3600), 0)
            alert, created = AdminAlert.objects.get_or_create(
                key=key,
                defaults={
                    "alert_type": "system",
                    "severity": "low",
                    "status": "open",
                    "title": "Lead not converted yet",
                    "message": f"Lead {application.reference_number} has not converted after {hours_waiting} hours.",
                    "source_reference": application.reference_number,
                    "metadata": {"reference_number": application.reference_number, "hours_waiting": hours_waiting},
                    "occurrences": 1,
                    "first_seen_at": timezone.now(),
                    "last_seen_at": timezone.now(),
                },
            )
            if not created:
                alert.message = f"Lead {application.reference_number} has not converted after {hours_waiting} hours."
                alert.metadata = {"reference_number": application.reference_number, "hours_waiting": hours_waiting}
                alert.status = "open"
                alert.last_seen_at = timezone.now()
                alert.occurrences = (alert.occurrences or 0) + 1
                alert.save(update_fields=["message", "metadata", "status", "last_seen_at", "occurrences", "updated_at"])
            results.append({"reference_number": application.reference_number, "hours_waiting": hours_waiting})
        except Exception:
            logger.exception("Failed unconverted lead scan for application: %s", getattr(application, "id", None))
    return results
