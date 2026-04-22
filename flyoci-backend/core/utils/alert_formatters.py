"""Helpers for formatting admin alerts and notifications."""

from __future__ import annotations

from typing import Any

MAX_NOTIFICATION_LENGTH = 60

ALERT_TYPE_LABEL_MAP = {
    "changed_status": "Stage Change",
    "login": "Staff Login",
    "login_success": "Staff Login",
    "login_failed": "Login Failed",
    "account_locked": "Account Locked",
    "admin_alert_status_updated": "Alert Update",
    "payment_received": "Payment",
    "document_uploaded": "Document Upload",
    "correction_requested": "Correction",
    "sla_breach": "SLA Breach",
    "audit_completed": "Audit Done",
    "security_breach": "Security Breach",
    "follow_up_required": "Follow Up Required",
    "lead_converted": "Lead Converted",
    "staff_idle": "Staff Idle",
}


def _safe_text(value: Any) -> str:
    """Convert a value to a stripped string while handling None safely."""
    if value is None:
        return ""
    return str(value).strip()


def _safe_lower(value: Any) -> str:
    """Convert any value to lowercase text safely."""
    return _safe_text(value).lower()


def _truncate_message(message: str, max_len: int = MAX_NOTIFICATION_LENGTH) -> str:
    """Trim a message to a maximum length while preserving readability."""
    text = _safe_text(message)
    if len(text) <= max_len:
        return text
    return f"{text[: max_len - 3].rstrip()}..."


def _extract_field(alert: Any, field_names: tuple[str, ...]) -> str:
    """Read the first non-empty field value from dict-like or object-like input."""
    if alert is None:
        return ""

    if isinstance(alert, dict):
        for field_name in field_names:
            value = alert.get(field_name)
            if _safe_text(value):
                return _safe_text(value)
        return ""

    for field_name in field_names:
        value = getattr(alert, field_name, "")
        if _safe_text(value):
            return _safe_text(value)

    return ""


def parse_alert_metadata(metadata: Any) -> dict[str, str]:
    """Parse pipe-separated metadata safely into key-value pairs."""
    if isinstance(metadata, dict):
        return {str(key).strip(): _safe_text(value) for key, value in metadata.items() if _safe_text(key)}

    metadata_text = _safe_text(metadata)
    if not metadata_text:
        return {}

    parsed: dict[str, str] = {}
    for segment in metadata_text.split("|"):
        piece = segment.strip()
        if not piece:
            continue
        if ":" in piece:
            key, value = piece.split(":", 1)
            key = key.strip()
            if key:
                parsed[key] = value.strip()
        else:
            parsed[piece] = ""

    return parsed


def humanize(stage_string: Any) -> str:
    """Convert stage/status keys from snake_case or transitions to readable Title Case text."""
    stage_text = _safe_text(stage_string)
    if not stage_text:
        return "Unknown"

    if "->" in stage_text:
        before, after = stage_text.split("->", 1)
        return f"{humanize(before)} to {humanize(after)}"

    normalized = stage_text.replace("-", " ").replace("_", " ").strip()
    if not normalized:
        return "Unknown"
    return " ".join(word.capitalize() for word in normalized.split())


def get_alert_type_label(action_type: Any) -> str:
    """Map technical action types to user-friendly labels."""
    return ALERT_TYPE_LABEL_MAP.get(_safe_lower(action_type), "System Activity")


def format_alert_message(alert: Any) -> str:
    """Build a clean human-readable alert message from action type and metadata."""
    action_type = _safe_lower(_extract_field(alert, ("action_type", "action", "alert_type", "type")))
    metadata_text = _extract_field(alert, ("metadata", "target", "message"))
    metadata = parse_alert_metadata(metadata_text)

    actor = (
        _extract_field(alert, ("actor", "staff_user_name", "resolved_by_name", "staff_name", "staff_user"))
        or "System Admin"
    )
    reference = (
        _extract_field(alert, ("reference", "source_reference"))
        or metadata.get("reference")
        or metadata.get("application_reference")
        or metadata.get("file")
        or "Unknown"
    )

    if action_type == "changed_status":
        transition = metadata.get("stage") or metadata.get("status") or ""
        if "->" in transition:
            old_stage, new_stage = transition.split("->", 1)
            return (
                f"Application {reference} moved from "
                f"{humanize(old_stage)} to {humanize(new_stage)}"
            )
        if transition:
            return f"Application {reference} moved to {humanize(transition)}"
        return f"Application {reference} stage was updated"

    if action_type in {"login", "login_success", "login_failed"}:
        login_status = _safe_lower(metadata.get("status"))
        if action_type == "login_failed" or login_status == "failed":
            return f"{actor} login attempt failed"
        return f"{actor} logged in successfully"

    if action_type == "account_locked":
        username = metadata.get("username") or actor
        return f"{username} account locked after failed attempts"

    if action_type == "admin_alert_status_updated":
        alert_id = metadata.get("alert_id") or "Unknown"
        status_value = humanize(metadata.get("status") or "updated")
        return f"Alert {alert_id} was {status_value} by {actor}"

    if metadata_text and "|" not in metadata_text and ":" not in metadata_text:
        return metadata_text

    return f"System activity by {actor} on {reference}"


def format_notification_message(alert: Any) -> str:
    """Return a concise notification message suitable for bell dropdown display."""
    action_type = _safe_lower(_extract_field(alert, ("action_type", "action", "alert_type", "type")))
    metadata = parse_alert_metadata(_extract_field(alert, ("metadata", "target", "message")))
    actor = _extract_field(alert, ("actor", "staff_user_name", "resolved_by_name", "staff_name")) or "Staff"
    reference = (
        _extract_field(alert, ("reference", "source_reference"))
        or metadata.get("reference")
        or metadata.get("application_reference")
        or "Application"
    )

    if action_type == "changed_status":
        transition = metadata.get("stage") or metadata.get("status") or ""
        next_stage = transition.split("->")[-1] if transition else "updated"
        message = f"{reference} - Moved to {humanize(next_stage)}"
        return _truncate_message(message)

    if action_type in {"login", "login_success", "login_failed"}:
        login_status = _safe_lower(metadata.get("status"))
        if action_type == "login_failed" or login_status == "failed":
            username = metadata.get("username") or actor
            return _truncate_message(f"{username} login failed")
        return _truncate_message(f"{actor} logged in")

    if action_type == "account_locked":
        username = metadata.get("username") or actor
        return _truncate_message(f"{username} account locked")

    if action_type == "admin_alert_status_updated":
        return _truncate_message(f"Alert dismissed by {actor}")

    fallback = format_alert_message(alert)
    return _truncate_message(fallback)
