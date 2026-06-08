"""In-app alerts and email for SLA / overdue task breaches."""
from __future__ import annotations

import logging

from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

from core.models import AdminAlert, Application, StaffUser, Task
from core.services.staff_revenue_service import build_application_staff_attribution

logger = logging.getLogger(__name__)

SLA_BREACH_ALERT_TYPE = "sla_breach"
CLOSED_TASK_STATUSES = {"completed", "cancelled"}


def _customer_name(application: Application | None) -> str:
    if not application:
        return ""
    user = getattr(application, "user", None)
    if not user:
        return ""
    full_name = f"{getattr(user, 'first_name', '')} {getattr(user, 'last_name', '')}".strip()
    return full_name or getattr(user, "email", "") or ""


def _task_display_name(task: Task) -> str:
    getter = getattr(task, "get_task_type_display", None)
    if callable(getter):
        return str(getter() or "").strip() or str(task.task_type or "").replace("_", " ").title()
    return str(task.task_type or "task").replace("_", " ").title()


def _task_notification_fields(task: Task | None, reference: str) -> dict:
    if not task:
        return {
            "task_name": "",
            "task_type": "",
            "file_reference": reference,
            "application_reference": reference,
            "customer_name": "",
        }
    app = task.application
    return {
        "task_name": _task_display_name(task),
        "task_type": str(task.task_type or "").replace("_", " "),
        "file_reference": reference,
        "application_reference": reference,
        "customer_name": _customer_name(app),
        "task_id": task.id,
        "application_id": app.id if app else task.application_id,
    }


def _latest_open_task_for_application(app_id: int) -> Task | None:
    return (
        Task.objects.filter(application_id=app_id)
        .exclude(status__in=CLOSED_TASK_STATUSES)
        .select_related("application", "application__user")
        .order_by("-updated_at", "-id")
        .first()
    )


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


def _send_email(subject: str, message: str, recipients: list[str]) -> None:
    cleaned = [email for email in recipients if email]
    if not cleaned:
        return
    try:
        send_mail(
            subject=subject,
            message=message,
            from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
            recipient_list=cleaned,
            html_message=_render_email_html(subject, f"<p>{message.replace(chr(10), '</p><p>')}</p>"),
            fail_silently=not settings.DEBUG,
        )
    except Exception as exc:
        logger.warning("SLA notification email failed (%s): %s", subject, exc)


def _create_sla_alert(
    *,
    key: str,
    title: str,
    message: str,
    source_reference: str,
    metadata: dict,
    severity: str = "high",
) -> tuple[AdminAlert, bool]:
    now_ts = timezone.now()
    alert, created = AdminAlert.objects.get_or_create(
        key=key,
        defaults={
            "alert_type": SLA_BREACH_ALERT_TYPE,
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
        return alert, True

    alert.alert_type = SLA_BREACH_ALERT_TYPE
    alert.severity = severity
    alert.title = title
    alert.message = message
    alert.source_reference = source_reference
    alert.metadata = metadata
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
    return alert, False


def _resolve_alert_keys(prefix: str, active_keys: set[str]) -> None:
    now_ts = timezone.now()
    (
        AdminAlert.objects.filter(key__startswith=prefix, status__in=["open", "acknowledged", "dismissed"])
        .exclude(key__in=active_keys)
        .update(status="resolved", resolved_at=now_ts, last_seen_at=now_ts)
    )


def _sla_breach_email_recipients(assigned_staff: StaffUser | None) -> list[str]:
    """Admin + assigned staff only (no broadcast to all ops/team)."""
    recipients: list[str] = []
    if assigned_staff and assigned_staff.is_active and assigned_staff.email:
        recipients.append(assigned_staff.email.strip())
    for email in _staff_emails(("admin","ops_manager")):
        if email and email not in recipients:
            recipients.append(email)
    fallback = (getattr(settings, "DEFAULT_OPS_EMAIL", "") or "").strip()
    if fallback and fallback not in recipients:
        recipients.append(fallback)
    return recipients


def _notify_sla_breach_recipients(
    *,
    title: str,
    message: str,
    assigned_staff: StaffUser | None,
) -> None:
    _send_email(f"FlyOCI - {title}", message, _sla_breach_email_recipients(assigned_staff))


def process_overdue_task_sla_notifications(*, now_ts=None) -> dict:
    """
    Notify assigned staff and admins when a task passes its deadline.
    Marks Task.is_sla_breached and creates per-task AdminAlert records.
    """
    now_ts = now_ts or timezone.now()
    overdue_qs = (
        Task.objects.filter(deadline__isnull=False, deadline__lt=now_ts)
        .exclude(status__in=CLOSED_TASK_STATUSES)
        .select_related("assigned_staff", "application", "application__user")
    )

    active_keys: set[str] = set()
    notified = 0

    for task in overdue_qs:
        if not task.is_sla_breached:
            Task.objects.filter(pk=task.pk).update(is_sla_breached=True)
            task.is_sla_breached = True

        reference = getattr(task.application, "reference_number", "") or f"APP-{task.application_id}"
        task_fields = _task_notification_fields(task, reference)
        task_name = task_fields["task_name"]
        customer_name = task_fields["customer_name"]
        deadline_label = timezone.localtime(task.deadline).strftime("%Y-%m-%d %H:%M") if task.deadline else "—"
        overdue_hours = max((now_ts - task.deadline).total_seconds() / 3600, 0) if task.deadline else 0
        staff = task.assigned_staff
        customer_suffix = f" ({customer_name})" if customer_name else ""

        key = f"sla-breach:task:{task.id}"
        active_keys.add(key)
        title = f"Task overdue: {task_name}{customer_suffix} — File {reference}"
        message = (
            f"Task deadline has passed ({deadline_label}).\n"
            f"Task: {task_name}{customer_suffix}\n"
            f"File: {reference}\n"
            f"Priority: {task.priority or 'medium'}\n"
            f"Overdue by: {overdue_hours:.1f} hour(s)\n"
            f"Assigned to: {(staff.full_name or staff.username) if staff else 'Unassigned'}"
        )
        metadata = {
            "notify_staff_id": staff.id if staff else None,
            "task_id": task.id,
            "application_id": task.application_id,
            "task_name": task_name,
            "task_type": task_fields["task_type"],
            "file_reference": reference,
            "application_reference": reference,
            "customer_name": customer_name,
            "priority": str(task.priority or "medium"),
            "deadline": task.deadline.isoformat() if task.deadline else None,
            "overdue_hours": round(overdue_hours, 1),
            "notify_roles": ["admin"],
            "breach_kind": "task_deadline",
        }
        severity = "critical" if str(task.priority or "").lower() in {"high", "urgent"} else "high"
        _, created = _create_sla_alert(
            key=key,
            title=title,
            message=message,
            source_reference=reference,
            metadata=metadata,
            severity=severity,
        )
        if created:
            notified += 1
            _notify_sla_breach_recipients(title=title, message=message, assigned_staff=staff)

    _resolve_alert_keys("sla-breach:task:", active_keys)

    Task.objects.filter(is_sla_breached=True, status__in=CLOSED_TASK_STATUSES).update(is_sla_breached=False)
    Task.objects.filter(is_sla_breached=True, deadline__gte=now_ts).update(is_sla_breached=False)

    return {"overdue_tasks": overdue_qs.count(), "new_notifications": notified}


def notify_application_stage_sla_breaches(
    *,
    stage_key: str,
    stage_alert_name: str,
    breached_apps: list[dict],
    threshold_hours: int,
) -> set[str]:
    """Notify assigned staff (and admins) when an application exceeds stage aging SLA."""
    active_keys: set[str] = set()
    if not breached_apps:
        return active_keys

    attribution = build_application_staff_attribution()
    refs_by_staff: dict[int, list[str]] = {}
    unassigned_refs: list[str] = []

    for item in breached_apps:
        ref = item.get("reference_number") or ""
        app_id = item.get("application_id")
        if not app_id:
            app = Application.objects.filter(reference_number=ref).only("id").first()
            app_id = app.id if app else None
        if not app_id:
            unassigned_refs.append(ref)
            continue
        staff_id = attribution.get(app_id)
        if staff_id:
            refs_by_staff.setdefault(staff_id, []).append(ref)
        else:
            unassigned_refs.append(ref)

    staff_map = {
        row.id: row
        for row in StaffUser.objects.filter(id__in=refs_by_staff.keys(), is_active=True)
    }

    for staff_id, refs in refs_by_staff.items():
        staff = staff_map.get(staff_id)
        sample = ", ".join(refs[:3])
        extra = f" (+{len(refs) - 3} more)" if len(refs) > 3 else ""
        primary_ref = refs[0] if refs else ""
        primary_app_id = next(
            (item.get("application_id") for item in breached_apps if item.get("reference_number") == primary_ref),
            None,
        )
        primary_task = _latest_open_task_for_application(primary_app_id) if primary_app_id else None
        if primary_task and primary_task.assigned_staff_id and primary_task.assigned_staff:
            staff = primary_task.assigned_staff
            staff_id = staff.id
        task_fields = _task_notification_fields(primary_task, primary_ref)
        task_name = task_fields.get("task_name") or stage_alert_name.replace("_", " ").title()
        title = f"Stage SLA breach: {task_name} — File {primary_ref}" if primary_ref else f"Stage SLA breach ({stage_key})"
        message = (
            f"{len(refs)} of your assigned case(s) exceeded the {stage_alert_name.replace('_', ' ')} SLA "
            f"({threshold_hours}h) in stage {stage_key}.\n"
            f"Task: {task_name}\n"
            f"Files: {sample}{extra}"
        )
        key = f"sla-breach:stage-staff:{stage_key}:{staff_id}"
        active_keys.add(key)
        metadata = {
            "notify_staff_id": staff_id,
            "stage": stage_key,
            "stage_alert_name": stage_alert_name,
            "breached_references": refs[:10],
            "file_reference": primary_ref,
            "application_reference": primary_ref,
            "task_name": task_name,
            "threshold_hours": threshold_hours,
            "notify_roles": ["admin"],
            "breach_kind": "stage_aging",
        }
        _, created = _create_sla_alert(
            key=key,
            title=title,
            message=message,
            source_reference=refs[0] if refs else f"stage:{stage_key}",
            metadata=metadata,
            severity="high" if len(refs) < 3 else "critical",
        )
        if created:
            _notify_sla_breach_recipients(title=title, message=message, assigned_staff=staff)

    if unassigned_refs:
        sample = ", ".join(unassigned_refs[:3])
        primary_ref = unassigned_refs[0]
        primary_app_id = next(
            (item.get("application_id") for item in breached_apps if item.get("reference_number") == primary_ref),
            None,
        )
        primary_task = _latest_open_task_for_application(primary_app_id) if primary_app_id else None
        task_fields = _task_notification_fields(primary_task, primary_ref)
        task_name = task_fields.get("task_name") or stage_alert_name.replace("_", " ").title()
        title = f"Unassigned SLA breach: {task_name} — File {primary_ref}"
        message = (
            f"{len(unassigned_refs)} case(s) breached {stage_alert_name.replace('_', ' ')} SLA "
            f"with no assigned staff.\n"
            f"Task: {task_name}\n"
            f"Files: {sample}"
        )
        key = f"sla-breach:stage-unassigned:{stage_key}"
        active_keys.add(key)
        metadata = {
            "stage": stage_key,
            "stage_alert_name": stage_alert_name,
            "breached_references": unassigned_refs[:10],
            "file_reference": primary_ref,
            "application_reference": primary_ref,
            "task_name": task_name,
            "threshold_hours": threshold_hours,
            "notify_roles": ["admin"],
            "breach_kind": "stage_aging_unassigned",
        }
        _, created = _create_sla_alert(
            key=key,
            title=title,
            message=message,
            source_reference=f"stage:{stage_key}",
            metadata=metadata,
            severity="high",
        )
        if created:
            _notify_sla_breach_recipients(title=title, message=message, assigned_staff=None)

    return active_keys
