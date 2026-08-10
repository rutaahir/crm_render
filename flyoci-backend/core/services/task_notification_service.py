"""Email and in-console alerts for task assignment and status changes."""
from __future__ import annotations

import logging
import re

from django.conf import settings
from core.services.email_delivery_log_service import send_tracked_email
from django.utils import timezone

from core.models import AdminAlert, StaffUser, Task
from core.services.task_notification_recipients import (
    admin_ops_notification_targets,
    apply_targets_to_alert_metadata,
    filter_emails_by_notification_module,
    resolve_task_related_targets,
)

logger = logging.getLogger(__name__)

TASK_ACTIVITY_ALERT_TYPE = "task_activity"
TASK_ASSIGNED_ALERT_TYPE = "task_assigned"

TASK_TYPE_LABELS = {
    "audit": "Assessment",
    "document_review": "Document Review",
    "form_filling": "Form Filling",
    "form_review": "Form Review",
    "submission": "Submission",
    "delivery_follow_up": "Delivery Follow-up",
    "other": "Other",
}


def _staff_display_name(staff: StaffUser) -> str:
    """Readable staff name for alerts and emails."""
    return (
        (staff.full_name or "").strip()
        or (staff.username or "").strip()
        or (getattr(staff, "email", "") or "").strip()
        or f"Staff #{staff.id}"
    )


def _format_priority_label(priority: str) -> str:
    return (priority or "medium").replace("_", " ").strip().title()


def _format_task_description_for_email(description: str) -> str:
    """Strip internal markers and return a readable summary for staff emails."""
    from core.utils.task_display import format_task_description_for_display

    text = format_task_description_for_display(description)
    return text or "No additional details."


def _render_email_html(title: str, body_html: str) -> str:
    from core.email_branding import render_email_html

    return render_email_html(title, body_html, footer_tagline="Admin Console")


def _upsert_task_alert(
    *,
    alert_type: str,
    key: str,
    title: str,
    message: str,
    source_reference: str,
    metadata: dict,
    severity: str = "medium",
) -> None:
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
            "metadata": metadata,
            "occurrences": 1,
            "first_seen_at": now_ts,
            "last_seen_at": now_ts,
        },
    )
    if created:
        return

    alert.alert_type = alert_type
    alert.severity = severity or alert.severity
    alert.status = "open"
    alert.title = title
    alert.message = message
    alert.source_reference = source_reference
    alert.metadata = metadata
    alert.last_seen_at = now_ts
    alert.occurrences = (alert.occurrences or 0) + 1
    alert.acknowledged_at = None
    alert.resolved_at = None
    alert.resolved_by = None
    alert.save(
        update_fields=[
            "alert_type",
            "severity",
            "status",
            "title",
            "message",
            "source_reference",
            "metadata",
            "last_seen_at",
            "occurrences",
            "acknowledged_at",
            "resolved_at",
            "resolved_by",
            "updated_at",
        ]
    )


def _task_context(task: Task) -> dict[str, str]:
    application = task.application
    reference = getattr(application, "reference_number", "") or f"APP-{getattr(application, 'id', '')}"
    from core.utils.customer_name import resolve_application_customer_name

    customer_name = resolve_application_customer_name(application)
    task_type_key = str(task.task_type or "").strip().lower()
    task_label = TASK_TYPE_LABELS.get(
        task_type_key,
        task.get_task_type_display() if hasattr(task, "get_task_type_display") else task_type_key.replace("_", " ").title(),
    )
    file_number = (getattr(application, "file_number", "") or "").strip()
    return {
        "reference": reference,
        "file_number": file_number or reference,
        "file_reference": reference,
        "task_name": str(task_label),
        "task_label": str(task_label),
        "task_type": task_type_key,
        "customer_name": customer_name or "—",
        "priority": _format_priority_label(str(task.priority or "medium")),
        "description": _format_task_description_for_email(str(task.description or "")),
        "deadline": timezone.localtime(task.deadline).strftime("%d %b %Y, %H:%M") if task.deadline else "Not set",
    }


def _task_ids_payload(task: Task, ctx: dict[str, str]) -> list[dict]:
    return [
        {
            "id": task.id,
            "priority": ctx["priority"],
            "task_type": ctx["task_type"],
            "deadline": task.deadline.isoformat() if task.deadline else None,
            "application__reference_number": ctx["reference"],
        }
    ]


def _create_staff_task_assigned_alert(
    task: Task,
    staff: StaffUser,
    *,
    assigned_by: StaffUser | None = None,
    assignment_source: str = "manual",
    notify_targets: dict | None = None,
) -> None:
    ctx = _task_context(task)
    assigned_by_label = (assigned_by.full_name or assigned_by.username) if assigned_by else ""
    staff_label = _staff_display_name(staff)
    assignment_line = (
        f"Auto-assigned to: {staff_label}"
        if assignment_source == "auto"
        else f"Routed to: {staff_label}"
        if assignment_source == "routing"
        else f"Peer-reassigned to: {staff_label}"
        if assignment_source == "peer_reassign"
        else f"Assigned to: {staff_label}"
    )
    title = (
        f"{ctx['task_label']} auto-assigned to {staff_label} — {ctx['file_number']}"
        if assignment_source == "auto"
        else f"{ctx['task_label']} routed to {staff_label} — {ctx['file_number']}"
        if assignment_source == "routing"
        else f"{ctx['task_label']} peer-reassigned to {staff_label} — {ctx['file_number']}"
        if assignment_source == "peer_reassign"
        else f"{ctx['task_label']} assigned to {staff_label} — {ctx['file_number']}"
    )
    message = (
        f"Task: {ctx['task_label']}\n"
        f"Case: {ctx['file_number']} (ref {ctx['reference']})\n"
        f"Customer: {ctx['customer_name']}\n"
        f"{assignment_line}\n"
        f"Priority: {ctx['priority']}\n"
        f"Deadline: {ctx['deadline']}\n\n"
        f"{ctx['description']}"
    )
    metadata = apply_targets_to_alert_metadata(
        {
            "task_id": task.id,
            "application_id": task.application_id,
            "task_name": ctx["task_name"],
            "task_label": ctx["task_label"],
            "task_type": ctx["task_type"],
            "file_number": ctx["file_number"],
            "file_reference": ctx["file_reference"],
            "application_reference": ctx["file_reference"],
            "customer_name": ctx["customer_name"],
            "priority": ctx["priority"],
            "assignment_source": assignment_source,
            "assigned_by_id": assigned_by.id if assigned_by else None,
            "assigned_by_name": assigned_by_label or None,
            "assigned_staff_id": staff.id,
            "assigned_staff_name": staff_label,
            "task_ids": _task_ids_payload(task, ctx),
        },
        notify_targets or resolve_task_related_targets(task.application_id, prefer_task=task),
    )
    _upsert_task_alert(
        alert_type=TASK_ASSIGNED_ALERT_TYPE,
        key=f"task-assigned:{task.id}:{staff.id}:{timezone.now().strftime('%Y%m%d%H%M%S')}",
        title=title,
        message=message,
        source_reference=ctx["reference"],
        metadata=metadata,
    )


def notify_staff_task_assigned(
    task: Task,
    *,
    assigned_by: StaffUser | None = None,
    assignment_source: str = "manual",
    staff: StaffUser | None = None,
) -> None:
    assignee = staff or task.assigned_staff
    if not assignee:
        return

    notify_targets = resolve_task_related_targets(task.application_id, prefer_task=task)
    _create_staff_task_assigned_alert(
        task,
        assignee,
        assigned_by=assigned_by,
        assignment_source=assignment_source,
        notify_targets=notify_targets,
    )

    # If this is an express case and the assignee is on leave today, alert admin.
    try:
        from core.services.staff_leave_express_alert_service import (
            notify_admin_if_leave_has_express_tickets,
        )
        from core.services.task_routing_service import application_is_express
        from core.models import StaffLeave

        if application_is_express(getattr(task, "application", None)):
            leave = (
                StaffLeave.objects.filter(staff=assignee, date=timezone.localdate())
                .order_by("-id")
                .first()
            )
            if leave:
                notify_admin_if_leave_has_express_tickets(
                    staff_user=assignee,
                    leave=leave,
                    send_email=True,
                )
    except Exception:
        logger.exception(
            "Leave+express notify after assign failed task_id=%s staff_id=%s",
            getattr(task, "id", None),
            getattr(assignee, "id", None),
        )

    recipients = filter_emails_by_notification_module(
        list(notify_targets.get("emails") or []),
        "tasks",
    )
    if not recipients:
        return

    ctx = _task_context(task)
    assigned_by_label = ""
    if assigned_by:
        assigned_by_label = assigned_by.full_name or assigned_by.username
    staff_label = _staff_display_name(assignee)
    source_label = {
        "manual": f"A task was assigned to {staff_label}.",
        "admin": f"An admin assigned a task to {staff_label}.",
        "auto": f"A task was auto-assigned to {staff_label}.",
        "peer_reassign": f"A colleague reassigned a task to {staff_label}.",
    }.get(assignment_source, f"A task was assigned to {staff_label}.")

    if assigned_by_label:
        source_label = f"{source_label} Assigned by {assigned_by_label}."

    subject = f"FlyOCI — {ctx['task_label']} assigned ({ctx['file_number']})"
    plain = (
        f"{source_label}\n\n"
        f"Task: {ctx['task_label']}\n"
        f"Case: {ctx['file_number']} (ref {ctx['reference']})\n"
        f"Customer: {ctx['customer_name']}\n"
        f"Priority: {ctx['priority']}\n"
        f"Deadline: {ctx['deadline']}\n\n"
        f"Details:\n{ctx['description']}"
    )
    html = _render_email_html(
        f"{ctx['task_label']} assigned",
        (
            f"<p>{source_label}</p>"
            f"<table style=\"border-collapse:collapse;margin:16px 0;\">"
            f"<tr><td style=\"padding:4px 12px 4px 0;color:#627D98;\"><strong>Task</strong></td>"
            f"<td>{ctx['task_label']}</td></tr>"
            f"<tr><td style=\"padding:4px 12px 4px 0;color:#627D98;\"><strong>Case</strong></td>"
            f"<td>{ctx['file_number']}</td></tr>"
            f"<tr><td style=\"padding:4px 12px 4px 0;color:#627D98;\"><strong>Reference</strong></td>"
            f"<td>{ctx['reference']}</td></tr>"
            f"<tr><td style=\"padding:4px 12px 4px 0;color:#627D98;\"><strong>Customer</strong></td>"
            f"<td>{ctx['customer_name']}</td></tr>"
            f"<tr><td style=\"padding:4px 12px 4px 0;color:#627D98;\"><strong>Priority</strong></td>"
            f"<td>{ctx['priority']}</td></tr>"
            f"<tr><td style=\"padding:4px 12px 4px 0;color:#627D98;\"><strong>Deadline</strong></td>"
            f"<td>{ctx['deadline']}</td></tr>"
            f"</table>"
            f"<p><strong>Details</strong></p>"
            f"<p>{ctx['description']}</p>"
        ),
    )

    try:
        send_tracked_email(
            subject=subject,
            message=plain,
            recipient_list=recipients,
            html_message=html,
            recipient_type="staff",
            context_label="task_assigned",
            application_reference=ctx["reference"],
            triggered_by=assigned_by_label or "system",
            fail_silently=not settings.DEBUG,
        )
    except Exception as exc:
        logger.warning("Failed to email task %s assignment recipients: %s", task.id, exc)


def notify_staff_help_needed(
    task: Task,
    *,
    actor: StaffUser | None = None,
    help_message: str = "",
) -> None:
    """Alert admin/ops when staff marks a task Waiting via Need help."""
    from core.models import StaffInternalMessage

    ctx = _task_context(task)
    actor_name = _staff_display_name(actor) if actor else "Staff"
    note = (help_message or "").strip() or (task.completion_notes or "").strip() or "No details provided."
    title = f"Staff needs help — {ctx['reference']}"
    message = (
        f"{actor_name} marked a task as Waiting and asked for help.\n"
        f"Case: {ctx['reference']}\n"
        f"Task: {ctx['task_label']}\n"
        f"Message: {note}"
    )

    metadata = {
        "task_id": task.id,
        "application_id": task.application_id,
        "application_reference": ctx["file_reference"],
        "file_reference": ctx["file_reference"],
        "task_type": ctx["task_type"],
        "task_label": ctx["task_label"],
        "customer_name": ctx["customer_name"],
        "help_message": note,
        "actor_staff_id": getattr(actor, "id", None),
        "actor_staff_name": actor_name,
        "notify_roles": ["admin", "ops_manager"],
        "status": "blocked",
    }

    _upsert_task_alert(
        alert_type="staff_help_needed",
        key=f"staff-help:{task.id}",
        title=title,
        message=message,
        source_reference=ctx["reference"],
        metadata=metadata,
        severity="high",
    )

    # Internal note(s) to admin only — not "All team".
    if task.application_id:
        try:
            admin_recipients = list(
                StaffUser.objects.filter(is_active=True, role="admin").order_by("id")[:20]
            )
            if not admin_recipients:
                admin_recipients = list(
                    StaffUser.objects.filter(is_active=True, role="ops_manager").order_by("id")[:10]
                )
            note_text = f"[Need help / Waiting] {note}"
            if admin_recipients:
                for admin in admin_recipients:
                    StaffInternalMessage.objects.create(
                        application_id=task.application_id,
                        sender=actor if isinstance(actor, StaffUser) else None,
                        recipient=admin,
                        message_text=note_text,
                    )
            else:
                # Fallback only if no admin/ops exists in the system.
                StaffInternalMessage.objects.create(
                    application_id=task.application_id,
                    sender=actor if isinstance(actor, StaffUser) else None,
                    recipient=None,
                    message_text=note_text,
                )
        except Exception as exc:
            logger.warning("Failed to create help internal note for task %s: %s", task.id, exc)

    recipients = filter_emails_by_notification_module(
        list(admin_ops_notification_targets().get("emails") or []),
        "staff_activity",
    )
    if not recipients:
        return
    subject = f"FlyOCI — {title}"
    try:
        send_tracked_email(
            subject=subject,
            message=message,
            recipient_list=recipients,
            html_message=_render_email_html(title, f"<p>{message.replace(chr(10), '</p><p>')}</p>"),
            recipient_type="staff",
            context_label="staff_help_needed",
            application_reference=ctx["reference"],
            triggered_by=actor_name,
            fail_silently=not settings.DEBUG,
        )
    except Exception as exc:
        logger.warning("Failed to email staff help alert for task %s: %s", task.id, exc)


def notify_admins_task_status_change(
    task: Task,
    *,
    previous_status: str,
    new_status: str,
    actor: StaffUser | None = None,
) -> None:
    normalized_new = str(new_status or "").strip().lower()
    if normalized_new == str(previous_status or "").strip().lower():
        return

    notify_statuses = {"in_progress", "completed", "blocked"}
    if normalized_new not in notify_statuses:
        return

    ctx = _task_context(task)
    staff_name = "Unassigned"
    if task.assigned_staff:
        staff_name = task.assigned_staff.full_name or task.assigned_staff.username
    actor_name = (actor.full_name or actor.username) if actor else staff_name

    status_label_map = {
        "in_progress": "in progress",
        "completed": "completed",
        "blocked": "waiting",
    }
    status_label = status_label_map.get(normalized_new, normalized_new.replace("_", " "))
    title = f"Task {status_label}: {ctx['reference']}"
    message = (
        f"{actor_name} marked task as {status_label}.\n"
        f"Reference: {ctx['reference']}\n"
        f"Task type: {ctx['task_type']}\n"
        f"Priority: {ctx['priority']}"
    )
    if task.completion_notes:
        message += f"\nNotes: {task.completion_notes}"

    notify_targets = resolve_task_related_targets(task.application_id, prefer_task=task)
    metadata = apply_targets_to_alert_metadata(
        {
            "task_id": task.id,
            "application_id": task.application_id,
            "task_name": ctx["task_name"],
            "task_label": ctx["task_label"],
            "task_type": ctx["task_type"],
            "file_reference": ctx["file_reference"],
            "application_reference": ctx["file_reference"],
            "customer_name": ctx["customer_name"],
            "previous_status": previous_status,
            "new_status": normalized_new,
            "status": normalized_new,
            "assigned_staff_id": task.assigned_staff_id,
            "assigned_staff_name": staff_name,
            "actor_staff_id": getattr(actor, "id", None),
            "actor_staff_name": actor_name,
        },
        notify_targets,
    )

    _upsert_task_alert(
        alert_type=TASK_ACTIVITY_ALERT_TYPE,
        key=f"task-status:{task.id}:{normalized_new}:{timezone.now().strftime('%Y%m%d%H%M')}",
        title=title,
        message=message,
        source_reference=ctx["reference"],
        metadata=metadata,
    )

    recipients = filter_emails_by_notification_module(
        list(notify_targets.get("emails") or []),
        "tasks",
    )
    if not recipients:
        return

    subject = f"FlyOCI - {title}"
    try:
        send_tracked_email(
            subject=subject,
            message=message,
            recipient_list=recipients,
            html_message=_render_email_html(title, f"<p>{message.replace(chr(10), '</p><p>')}</p>"),
            recipient_type="staff",
            context_label="task_status_change",
            application_reference=ctx["reference"],
            triggered_by=actor_name,
            fail_silently=not settings.DEBUG,
        )
    except Exception as exc:
        logger.warning("Failed to email admins about task %s status change: %s", task.id, exc)
