"""Helpers for formatting admin alerts and notifications."""

from __future__ import annotations

from typing import Any

MAX_NOTIFICATION_LENGTH = 100

TASK_TYPE_LABEL_MAP = {
    "audit": "Assessment",
    "document_review": "Document Review",
    "form_filling": "Form Filling",
    "form_review": "Form Review",
    "submission": "Submission",
    "delivery_follow_up": "Delivery Follow-up",
    "other": "Other",
}


def resolve_task_display_label(metadata: dict[str, Any]) -> str:
    """Readable task name for bell notifications (never generic 'task')."""
    task_label = _safe_text(metadata.get("task_label"))
    if task_label and task_label.lower() not in {"task", "other"}:
        return task_label

    raw_type = _safe_lower(metadata.get("task_type", "")).replace(" ", "_")
    if raw_type in TASK_TYPE_LABEL_MAP:
        return TASK_TYPE_LABEL_MAP[raw_type]

    task_ids = metadata.get("task_ids")
    if isinstance(task_ids, list) and task_ids:
        first = task_ids[0]
        if isinstance(first, dict):
            nested_type = _safe_lower(first.get("task_type", "")).replace(" ", "_")
            if nested_type in TASK_TYPE_LABEL_MAP:
                return TASK_TYPE_LABEL_MAP[nested_type]

    task_name = _safe_text(metadata.get("task_name"))
    if task_name and task_name.lower() not in {"task", "other"}:
        return humanize(task_name)

    if raw_type:
        return humanize(raw_type)

    return "Case task"


def _resolve_assignee_display_name(metadata: dict[str, Any], *, alert_message: str = "") -> str:
    """Resolve assignee name from metadata, DB, or stored alert body."""
    name = _safe_text(metadata.get("assigned_staff_name"))
    if name and name.lower() not in {"staff", "staff member"}:
        return name

    staff_id = metadata.get("assigned_staff_id") or metadata.get("notify_staff_id")
    if staff_id is not None:
        try:
            from core.models import StaffUser

            staff = StaffUser.objects.filter(id=int(staff_id)).only("full_name", "username", "email").first()
            if staff:
                resolved = (
                    (staff.full_name or "").strip()
                    or (staff.username or "").strip()
                    or (getattr(staff, "email", "") or "").strip()
                )
                if resolved:
                    return resolved
        except (TypeError, ValueError):
            pass

    task_id = metadata.get("task_id")
    if task_id is not None:
        try:
            from core.models import Task

            task = (
                Task.objects.select_related("assigned_staff")
                .filter(id=int(task_id))
                .only("id", "assigned_staff__full_name", "assigned_staff__username")
                .first()
            )
            if task and task.assigned_staff:
                resolved = (task.assigned_staff.full_name or task.assigned_staff.username or "").strip()
                if resolved:
                    return resolved
        except (TypeError, ValueError):
            pass

    for line in (alert_message or "").splitlines():
        stripped = line.strip()
        lower = stripped.lower()
        if lower.startswith("auto-assigned to:") or lower.startswith("assigned to:"):
            parsed = stripped.split(":", 1)[1].strip()
            if parsed:
                return parsed

    return name or "Staff"


def _format_task_assignment_verb(
    metadata: dict[str, Any],
    *,
    viewer_staff_id: int | None = None,
    viewer_role: str = "",
    alert_message: str = "",
) -> str:
    """Role-aware assignment line for bell notifications."""
    assignee_id = metadata.get("assigned_staff_id") or metadata.get("notify_staff_id")
    assignee_name = _resolve_assignee_display_name(metadata, alert_message=alert_message)
    assigner = _safe_text(metadata.get("assigned_by_name"))
    assignment_source = _safe_lower(metadata.get("assignment_source"))
    if not assignment_source and "auto-assigned" in f"{alert_message} {_safe_text(metadata.get('title'))}".lower():
        assignment_source = "auto"
    viewer_role_key = _safe_lower(viewer_role)

    is_viewer_assignee = False
    if viewer_staff_id is not None and assignee_id is not None:
        try:
            is_viewer_assignee = int(viewer_staff_id) == int(assignee_id)
        except (TypeError, ValueError):
            is_viewer_assignee = False

    is_admin_viewer = viewer_role_key in {"admin", "ops_manager"}

    if assignment_source == "auto":
        if is_viewer_assignee:
            return "Auto-assigned to you"
        return f"Auto-assigned to {assignee_name}"

    if assignment_source == "peer_reassign":
        if is_viewer_assignee:
            if assigner:
                return f"Reassigned to you by {assigner}"
            return "Reassigned to you"
        if assigner:
            return f"Peer-reassigned to {assignee_name} by {assigner}"
        return f"Peer-reassigned to {assignee_name}"

    if is_viewer_assignee:
        if assigner:
            return f"Assigned to you by {assigner}"
        return "Assigned to you"

    if is_admin_viewer:
        if assigner:
            return f"Assigned to {assignee_name} by {assigner}"
        return f"Assigned to {assignee_name}"

    if assigner:
        return f"Assigned to {assignee_name} by {assigner}"
    return f"Assigned to {assignee_name}"


def _format_task_assigned_line(
    metadata: dict[str, Any],
    reference: str,
    *,
    alert_message: str = "",
    viewer_staff_id: int | None = None,
    viewer_role: str = "",
    max_len: int = 140,
) -> str:
    task_label = resolve_task_display_label(metadata)
    file_ref = (
        _safe_text(metadata.get("file_number"))
        or _safe_text(metadata.get("file_reference"))
        or reference
    )
    verb = _format_task_assignment_verb(
        metadata,
        viewer_staff_id=viewer_staff_id,
        viewer_role=viewer_role,
        alert_message=alert_message,
    )
    priority = _safe_text(metadata.get("priority"))
    suffix = f" · {priority} priority" if priority else ""
    return _truncate_message(f"{task_label} — {verb} — {file_ref}{suffix}", max_len=max_len)


def _document_upload_type_labels(metadata: dict[str, Any]) -> list[str]:
    preset = metadata.get("document_types")
    if isinstance(preset, list) and preset:
        return [_safe_text(label) for label in preset if _safe_text(label)]

    docs = metadata.get("documents")
    if not isinstance(docs, list):
        return []

    seen: set[str] = set()
    labels: list[str] = []
    for item in docs:
        if not isinstance(item, dict):
            continue
        label = (
            _safe_text(item.get("document_type_label"))
            or humanize(item.get("document_type"))
        )
        key = label.lower()
        if not label or key in seen:
            continue
        seen.add(key)
        labels.append(label)
    return labels


def _format_document_upload_notification(metadata: dict[str, Any], reference: str) -> str:
    file_number = _safe_text(metadata.get("file_number")) or reference
    is_reupload = bool(metadata.get("is_reupload"))
    action = "Re-uploaded" if is_reupload else "Uploaded"
    type_labels = _document_upload_type_labels(metadata)
    types_summary = ", ".join(type_labels) if type_labels else "documents"
    deadline = _safe_text(metadata.get("review_deadline_label"))
    deadline_bit = f" · Review by {deadline}" if deadline else ""
    count = metadata.get("document_count")
    if count not in (None, "", 0) and len(type_labels) < int(count):
        return _truncate_message(
            f"{file_number}: {types_summary} {action} ({count} files){deadline_bit}",
            max_len=140,
        )
    return _truncate_message(f"{file_number}: {types_summary} {action}{deadline_bit}", max_len=140)


def document_upload_notification_type_label(metadata: dict[str, Any]) -> str:
    return "Document Re-upload" if metadata.get("is_reupload") else "Document Upload"


def dedupe_document_upload_bell_notifications(notifications: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep one bell row per case per upload round (newest wins)."""
    upload_winners: dict[tuple, dict[str, Any]] = {}
    others: list[dict[str, Any]] = []

    for item in notifications:
        if item.get("type") != "document_uploaded":
            others.append(item)
            continue
        app_id = item.get("application_id") or 0
        round_key = item.get("upload_round") or ("reupload" if item.get("is_reupload") else "initial")
        dedupe_key = (app_id, round_key)
        existing = upload_winners.get(dedupe_key)
        if not existing or (item.get("timestamp") or "") > (existing.get("timestamp") or ""):
            upload_winners[dedupe_key] = item

    return others + list(upload_winners.values())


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
    "audit_completed": "Assessment Done",
    "security_breach": "Security Breach",
    "follow_up_required": "Follow Up Required",
    "lead_converted": "Lead Converted",
    "staff_idle": "Staff Idle",
    "staff_leave_express": "Leave + Express Tickets",
    "task_reassign_pending": "Reassign Approval",
    "staff_help_needed": "Staff Needs Help",
    "task_assigned": "Task Assigned",
    "task_activity": "Task Update",
    "form_review_pending": "Form Review",
    "submission_ready": "Submission",
    "submitted_monitoring": "Submitted — Monitor Result",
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
    """Read the first non-empty string field from dict-like or object-like input."""
    if alert is None:
        return ""

    if isinstance(alert, dict):
        for field_name in field_names:
            value = alert.get(field_name)
            if isinstance(value, (dict, list)):
                continue
            if _safe_text(value):
                return _safe_text(value)
        return ""

    for field_name in field_names:
        value = getattr(alert, field_name, "")
        if isinstance(value, (dict, list)):
            continue
        if _safe_text(value):
            return _safe_text(value)

    return ""


def _extract_metadata(alert: Any) -> dict[str, Any]:
    """Return alert metadata as a dict (handles JSON dict or legacy string formats)."""
    if alert is None:
        return {}

    raw: Any = None
    if isinstance(alert, dict):
        raw = alert.get("metadata")
        if raw in (None, ""):
            raw = alert.get("target")
    else:
        raw = getattr(alert, "metadata", None)

    return parse_alert_metadata(raw if raw is not None else {})


def parse_alert_metadata(metadata: Any) -> dict[str, Any]:
    """Parse pipe-separated metadata safely into key-value pairs."""
    if isinstance(metadata, dict):
        parsed: dict[str, Any] = {}
        for key, value in metadata.items():
            key_text = _safe_text(key)
            if not key_text:
                continue
            if isinstance(value, (list, dict, bool, int, float)):
                parsed[key_text] = value
            else:
                parsed[key_text] = _safe_text(value)
        return parsed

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


def overdue_stage_label(stage: Any) -> str:
    value = _safe_lower(stage)
    if value == "super_critical":
        return "Super Critical"
    if value == "critical":
        return "Critical"
    return "Overdue"


def get_alert_type_label(action_type: Any) -> str:
    """Map technical action types to user-friendly labels."""
    return ALERT_TYPE_LABEL_MAP.get(_safe_lower(action_type), "System Activity")


def _metadata_reference(metadata: dict[str, Any], fallback: str = "Application") -> str:
    refs = metadata.get("breached_references")
    if isinstance(refs, list) and refs:
        return _safe_text(refs[0]) or fallback
    return (
        _safe_text(metadata.get("file_reference"))
        or _safe_text(metadata.get("reference"))
        or _safe_text(metadata.get("application_reference"))
        or fallback
    )


def _task_file_notification_line(
    metadata: dict[str, Any],
    reference: str,
    *,
    suffix: str = "",
) -> str:
    task_name = resolve_task_display_label(metadata)
    file_ref = _safe_text(metadata.get("file_reference")) or reference or _metadata_reference(metadata)
    customer = _safe_text(metadata.get("customer_name"))
    customer_bit = f" ({customer})" if customer else ""
    base = f"Task {task_name}{customer_bit} — File {file_ref}"
    return f"{base}{suffix}" if suffix else base


def _format_sla_breach_message(
    *,
    metadata: dict[str, Any],
    reference: str,
    title: str = "",
    body: str = "",
    concise: bool = False,
) -> str:
    """Build a specific SLA / overdue message instead of generic system activity."""
    if title and not metadata.get("breach_kind"):
        cleaned_title = _safe_text(title)
        if cleaned_title and concise:
            if reference and reference not in cleaned_title:
                return f"{cleaned_title} — {reference}"
            return cleaned_title

    if body and not metadata.get("breach_kind"):
        first_line = body.split("\n", 1)[0].strip()
        if first_line:
            return first_line if concise else body.strip()

    breach_kind = _safe_lower(metadata.get("breach_kind"))
    ref = reference or _metadata_reference(metadata)
    stage = humanize(metadata.get("stage") or "")
    stage_alert = humanize(metadata.get("stage_alert_name") or "")
    threshold = metadata.get("threshold_hours")
    threshold_label = f"{threshold}h" if threshold not in (None, "") else "SLA"

    if breach_kind == "task_deadline":
        overdue_hours = metadata.get("overdue_hours")
        overdue_label = f"{overdue_hours}h overdue" if overdue_hours not in (None, "") else "overdue"
        required_action = _safe_text(metadata.get("required_action"))
        overdue_lbl = overdue_stage_label(metadata.get("overdue_stage"))
        if concise:
            if required_action:
                return f"{overdue_lbl}: {required_action} — {ref} ({overdue_label})"
            return _task_file_notification_line(metadata, ref, suffix=f" — {overdue_lbl} {overdue_label}")
        return (
            f"{overdue_lbl}: {required_action or 'Review overdue case'} for "
            f"{_task_file_notification_line(metadata, ref)}. Deadline passed ({overdue_label})."
        )

    if breach_kind == "staff_overdue":
        staff_name = _safe_text(metadata.get("staff_name")) or "Staff"
        count = metadata.get("overdue_count") or 1
        required_action = _safe_text(metadata.get("required_action"))
        overdue_lbl = overdue_stage_label(metadata.get("overdue_stage"))
        if concise:
            return f"{overdue_lbl}: {staff_name} — {required_action or f'{count} overdue case(s)'}"
        return (
            f"{overdue_lbl}: {staff_name} has {count} overdue case(s). "
            f"Required action: {required_action or 'Clear overdue tasks'}."
        )

    if breach_kind == "stage_aging":
        label = stage_alert or stage or "Stage"
        count = metadata.get("breached_references")
        count_n = len(count) if isinstance(count, list) else 1
        if concise:
            if count_n > 1:
                return f"{label} SLA exceeded ({threshold_label}) — {count_n} files"
            return f"{label} SLA exceeded ({threshold_label}) — {_task_file_notification_line(metadata, ref)}"
        return (
            f"{label} SLA exceeded ({threshold_label}) in {stage or 'pipeline'}. "
            f"{_task_file_notification_line(metadata, ref)}. "
            f"{count_n} assigned case(s) need attention."
        )

    if breach_kind == "stage_aging_unassigned":
        if concise:
            return f"Unassigned {stage_alert or 'stage'} SLA — {_task_file_notification_line(metadata, ref)}"
        return f"Case past {stage_alert or 'stage'} SLA with no assigned staff. {_task_file_notification_line(metadata, ref)}."

    breached_count = metadata.get("breached_count")
    if breached_count:
        if concise:
            return f"{humanize(stage or stage_alert or 'Pipeline')} SLA breach — {breached_count} case(s)"
        return f"{breached_count} case(s) exceeded {stage or 'pipeline'} stage SLA ({threshold_label})."

    if metadata.get("count"):
        count = metadata.get("count")
        actions = metadata.get("required_actions") or metadata.get("required_action")
        action_text = ""
        if isinstance(actions, list) and actions:
            action_text = ", ".join(str(item) for item in actions[:3])
        elif actions:
            action_text = str(actions)
        if concise:
            return (
                f"High-priority overdue — {action_text}"
                if action_text
                else f"High-priority tasks overdue — {count} task(s)"
            )
        if action_text:
            return f"{count} high/urgent task(s) passed their deadline. Required action: {action_text}."
        return f"{count} high/urgent task(s) passed their deadline."

    if title:
        return _safe_text(title)
    if body:
        return body.split("\n", 1)[0].strip()
    return f"SLA breach — {ref}"


def format_alert_message(
    alert: Any,
    *,
    viewer_staff_id: int | None = None,
    viewer_role: str = "",
) -> str:
    """Build a clean human-readable alert message from action type and metadata."""
    action_type = _safe_lower(_extract_field(alert, ("action_type", "action", "alert_type", "type")))
    metadata = _extract_metadata(alert)

    actor = (
        _extract_field(alert, ("actor", "staff_user_name", "resolved_by_name", "staff_name", "staff_user"))
        or "System Admin"
    )
    reference = (
        _extract_field(alert, ("reference", "source_reference"))
        or metadata.get("file_reference")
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

    if action_type == "document_uploaded":
        return _format_document_upload_notification(metadata, reference)

    if action_type == "sla_breach":
        return _format_sla_breach_message(
            metadata=metadata,
            reference=reference,
            title=_extract_field(alert, ("title",)),
            body=_extract_field(alert, ("message",)),
            concise=False,
        )

    if action_type == "task_assigned":
        return _format_task_assigned_line(
            metadata,
            reference,
            alert_message=_extract_field(alert, ("message",)),
            viewer_staff_id=viewer_staff_id,
            viewer_role=viewer_role,
            max_len=240,
        )

    if action_type == "task_activity":
        status_value = metadata.get("new_status") or metadata.get("status") or "updated"
        actor_name = metadata.get("actor_staff_name") or actor
        task_label = resolve_task_display_label(metadata)
        file_ref = (
            _safe_text(metadata.get("file_number"))
            or _safe_text(metadata.get("file_reference"))
            or reference
        )
        return f"{task_label} {humanize(status_value)} — {actor_name} — {file_ref}"

    stored_body = _extract_field(alert, ("message",))
    if stored_body and action_type not in {"", "system"}:
        return stored_body.split("\n", 1)[0].strip()

    legacy_metadata = _extract_field(alert, ("metadata", "target"))
    if legacy_metadata and "|" not in legacy_metadata and ":" not in legacy_metadata:
        return legacy_metadata

    return f"System activity by {actor} on {reference}"


def format_notification_message(
    alert: Any,
    *,
    viewer_staff_id: int | None = None,
    viewer_role: str = "",
) -> str:
    """Return a concise notification message suitable for bell dropdown display."""
    action_type = _safe_lower(_extract_field(alert, ("action_type", "action", "alert_type", "type")))
    metadata = _extract_metadata(alert)
    actor = _extract_field(alert, ("actor", "staff_user_name", "resolved_by_name", "staff_name")) or "Staff"
    reference = (
        _extract_field(alert, ("reference", "source_reference"))
        or metadata.get("file_reference")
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

    if action_type == "document_uploaded":
        return _format_document_upload_notification(metadata, reference)

    if action_type == "task_assigned":
        stored_body = _extract_field(alert, ("message",))
        return _format_task_assigned_line(
            metadata,
            reference,
            alert_message=stored_body,
            viewer_staff_id=viewer_staff_id,
            viewer_role=viewer_role,
        )

    if action_type == "task_activity":
        status_value = metadata.get("new_status") or metadata.get("status") or "updated"
        actor_name = metadata.get("actor_staff_name") or actor
        task_label = resolve_task_display_label(metadata)
        file_ref = (
            _safe_text(metadata.get("file_number"))
            or _safe_text(metadata.get("file_reference"))
            or reference
        )
        return _truncate_message(
            f"{task_label} {humanize(status_value)} — {actor_name} — {file_ref}",
            max_len=140,
        )

    if action_type == "sla_breach":
        message = _format_sla_breach_message(
            metadata=metadata,
            reference=reference,
            title=_extract_field(alert, ("title",)),
            body=_extract_field(alert, ("message",)),
            concise=True,
        )
        return _truncate_message(message, max_len=140)

    if action_type == "payment_pending":
        return _truncate_message(f"Payment issue — {reference}")

    if action_type == "correction":
        return _truncate_message(f"Correction pending — {reference}")

    if action_type == "staff_idle":
        return _truncate_message(f"Staff idle alert — {actor}")

    if action_type == "staff_leave_express":
        return _truncate_message(f"Express tickets on leave — {actor}", max_len=140)

    if action_type == "task_reassign_pending":
        title = _extract_field(alert, ("title",))
        body = _extract_field(alert, ("message",))
        return _truncate_message(title or body or f"Staff reassign needs approval — {reference}", max_len=140)

    if action_type == "staff_help_needed":
        title = _extract_field(alert, ("title",))
        body = _extract_field(alert, ("message", "help_message"))
        return _truncate_message(title or body or f"Staff needs help — {reference}", max_len=140)

    stored_body = _extract_field(alert, ("message",))
    if stored_body and action_type not in {"", "system"}:
        return _truncate_message(stored_body.split("\n", 1)[0].strip(), max_len=120)

    fallback = format_alert_message(
        alert,
        viewer_staff_id=viewer_staff_id,
        viewer_role=viewer_role,
    )
    return _truncate_message(fallback, max_len=120)
