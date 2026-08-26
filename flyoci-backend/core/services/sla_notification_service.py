"""In-app alerts and email for SLA / overdue task breaches."""
from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from core.models import AdminAlert, Application, StaffUser, Task
from core.services.staff_revenue_service import build_application_staff_attribution

logger = logging.getLogger(__name__)

SLA_BREACH_ALERT_TYPE = "sla_breach"
CLOSED_TASK_STATUSES = {"completed", "cancelled"}

# Continuous overdue stages for admin. Express / urgent jumps to critical immediately.
CRITICAL_HOURS = 24
SUPER_CRITICAL_HOURS = 72
EXPRESS_SUPER_CRITICAL_HOURS = 12
CRITICAL_RENOTIFY_HOURS = 24
SUPER_CRITICAL_RENOTIFY_HOURS = 12

TASK_REQUIRED_ACTION = {
    "audit": "Complete assessment",
    "document_review": "Review uploaded documents",
    "form_filling": "Fill the application form",
    "form_review": "Complete form review",
    "submission": "Submit to embassy / VFS",
    "delivery_follow_up": "Follow up on delivery",
    "other": "Complete assigned task",
}


def _customer_name(application: Application | None) -> str:
    from core.utils.customer_name import resolve_application_customer_name

    return resolve_application_customer_name(application)


def _task_display_name(task: Task) -> str:
    getter = getattr(task, "get_task_type_display", None)
    if callable(getter):
        return str(getter() or "").strip() or str(task.task_type or "").replace("_", " ").title()
    return str(task.task_type or "task").replace("_", " ").title()


def required_action_for_task(task: Task | None) -> str:
    if not task:
        return "Review overdue case"
    code = str(getattr(task, "task_type", "") or "").strip().lower()
    return TASK_REQUIRED_ACTION.get(code) or f"Complete {_task_display_name(task)}"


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


def _application_is_express(application: Application | None) -> bool:
    if application is None:
        return False
    try:
        from core.evisa import plan_code_is_express

        return plan_code_is_express(getattr(application, "fee_plan_code", "") or "")
    except Exception:
        code = str(getattr(application, "fee_plan_code", "") or "").strip().lower()
        return code.endswith("__express") or code.startswith("express") or code.startswith("urgent")


def overdue_stage(*, hours: float, is_express: bool, priority: str) -> str:
    """Return overdue_stage: overdue | critical | super_critical."""
    express_like = is_express or str(priority or "").lower() in {"high", "urgent"}
    if express_like:
        return "super_critical" if hours >= EXPRESS_SUPER_CRITICAL_HOURS else "critical"
    if hours >= SUPER_CRITICAL_HOURS:
        return "super_critical"
    if hours >= CRITICAL_HOURS:
        return "critical"
    return "overdue"


def overdue_severity(stage: str) -> str:
    if stage == "super_critical":
        return "super_critical"
    if stage == "critical":
        return "critical"
    return "high"


def overdue_stage_label(stage: str) -> str:
    if stage == "super_critical":
        return "Super Critical"
    if stage == "critical":
        return "Critical"
    return "Overdue"


def _should_renotify(*, created: bool, previous_stage: str | None, stage: str, last_emailed_at: Any, now_ts: datetime) -> bool:
    if created:
        return True
    if previous_stage != stage:
        return True
    last = _parse_iso_dt(last_emailed_at)
    if not last:
        return True
    hours = SUPER_CRITICAL_RENOTIFY_HOURS if stage == "super_critical" else CRITICAL_RENOTIFY_HOURS
    return (now_ts - last) >= timedelta(hours=hours)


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
    reopen_on_update: bool = False,
) -> tuple[AdminAlert, bool, str | None]:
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
        return alert, True, None

    previous_stage = None
    prev_meta = dict(alert.metadata or {}) if isinstance(alert.metadata, dict) else {}
    previous_stage = prev_meta.get("overdue_stage") or alert.severity
    if prev_meta.get("last_admin_emailed_at") and "last_admin_emailed_at" not in metadata:
        metadata = {**metadata, "last_admin_emailed_at": prev_meta.get("last_admin_emailed_at")}

    alert.alert_type = SLA_BREACH_ALERT_TYPE
    alert.severity = severity
    alert.title = title
    alert.message = message
    alert.source_reference = source_reference
    alert.metadata = metadata
    alert.last_seen_at = now_ts
    alert.occurrences = (alert.occurrences or 0) + 1
    if alert.status == "resolved" or reopen_on_update:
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
    return alert, False, previous_stage


def _resolve_alert_keys(prefix: str, active_keys: set[str]) -> None:
    now_ts = timezone.now()
    (
        AdminAlert.objects.filter(key__startswith=prefix, status__in=["open", "acknowledged", "dismissed"])
        .exclude(key__in=active_keys)
        .update(status="resolved", resolved_at=now_ts, last_seen_at=now_ts)
    )


def _stamp_emailed(alert: AdminAlert, *, now_ts: datetime) -> None:
    metadata = dict(alert.metadata or {}) if isinstance(alert.metadata, dict) else {}
    metadata["last_admin_emailed_at"] = now_ts.isoformat()
    alert.metadata = metadata
    alert.save(update_fields=["metadata", "updated_at"])


def _sla_breach_email_recipients(assigned_staff: StaffUser | None, *, admin_only: bool = False) -> list[str]:
    """Admin + ops. Assigned staff is included only on the first breach, not continuous reminders."""
    recipients: list[str] = []
    if not admin_only and assigned_staff and assigned_staff.is_active and assigned_staff.email:
        recipients.append(assigned_staff.email.strip())
    for email in _staff_emails(("admin", "ops_manager")):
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
    admin_only: bool = False,
) -> None:
    _send_email(f"FlyOCI - {title}", message, _sla_breach_email_recipients(assigned_staff, admin_only=admin_only))


def process_overdue_task_sla_notifications(*, now_ts=None) -> dict:
    """
    Notify assigned staff (first breach) and admins (first + continuous) when a task
    stays past its deadline. Escalates Critical → Super Critical while still overdue.
    """
    now_ts = now_ts or timezone.now()
    overdue_qs = (
        Task.objects.filter(deadline__isnull=False, deadline__lt=now_ts)
        .exclude(status__in=CLOSED_TASK_STATUSES)
        .select_related("assigned_staff", "application", "application__user", "application__service")
    )

    active_keys: set[str] = set()
    notified = 0
    by_staff: dict[int | None, list[Task]] = defaultdict(list)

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
        is_express = _application_is_express(getattr(task, "application", None))
        stage = overdue_stage(hours=overdue_hours, is_express=is_express, priority=str(task.priority or ""))
        severity = overdue_severity(stage)
        required_action = required_action_for_task(task)
        customer_suffix = f" ({customer_name})" if customer_name else ""
        stage_label = overdue_stage_label(stage)

        key = f"sla-breach:task:{task.id}"
        active_keys.add(key)
        title = f"{stage_label}: {required_action} — File {reference}"
        message = (
            f"Required action: {required_action}\n"
            f"Stage: {stage_label}\n"
            f"Task: {task_name}{customer_suffix}\n"
            f"File: {reference}\n"
            f"Deadline passed: {deadline_label} ({overdue_hours:.1f}h overdue)\n"
            f"Priority: {task.priority or 'medium'}"
            f"{' · Express' if is_express else ''}\n"
            f"Assigned to: {(staff.full_name or staff.username) if staff else 'Unassigned'}"
        )
        metadata = {
            "notify_staff_id": staff.id if staff else None,
            "task_id": task.id,
            "application_id": task.application_id,
            "task_name": task_name,
            "task_type": task_fields["task_type"],
            "required_action": required_action,
            "file_reference": reference,
            "application_reference": reference,
            "customer_name": customer_name,
            "priority": str(task.priority or "medium"),
            "deadline": task.deadline.isoformat() if task.deadline else None,
            "overdue_hours": round(overdue_hours, 1),
            "overdue_stage": stage,
            "is_express": is_express,
            "notify_roles": ["admin", "ops_manager"],
            "breach_kind": "task_deadline",
        }
        alert, created, previous_stage = _create_sla_alert(
            key=key,
            title=title,
            message=message,
            source_reference=reference,
            metadata=metadata,
            severity=severity,
        )
        last_emailed = (alert.metadata or {}).get("last_admin_emailed_at") if isinstance(alert.metadata, dict) else None
        should_email = _should_renotify(
            created=created,
            previous_stage=previous_stage,
            stage=stage,
            last_emailed_at=last_emailed,
            now_ts=now_ts,
        )
        if should_email:
            if not created and alert.status in {"acknowledged", "dismissed", "resolved"}:
                alert.status = "open"
                alert.acknowledged_at = None
                alert.resolved_at = None
                alert.resolved_by = None
                alert.save(update_fields=["status", "acknowledged_at", "resolved_at", "resolved_by", "updated_at"])
            _notify_sla_breach_recipients(
                title=title,
                message=message,
                assigned_staff=staff if created else None,
                admin_only=not created,
            )
            _stamp_emailed(alert, now_ts=now_ts)
            notified += 1

        by_staff[staff.id if staff else None].append(task)

    _notify_staff_overdue_digests(by_staff, now_ts=now_ts)
    _resolve_alert_keys("sla-breach:task:", active_keys)

    Task.objects.filter(is_sla_breached=True, status__in=CLOSED_TASK_STATUSES).update(is_sla_breached=False)
    Task.objects.filter(is_sla_breached=True, deadline__gte=now_ts).update(is_sla_breached=False)

    return {"overdue_tasks": overdue_qs.count(), "new_notifications": notified}


def _notify_staff_overdue_digests(by_staff: dict[int | None, list[Task]], *, now_ts: datetime) -> None:
    """One admin alert + email per staff member who still holds overdue cases."""
    active_keys: set[str] = set()
    staff_ids = [sid for sid in by_staff.keys() if sid]
    staff_map = {
        row.id: row
        for row in StaffUser.objects.filter(id__in=staff_ids)
    } if staff_ids else {}

    for staff_id, tasks in by_staff.items():
        if not tasks:
            continue
        staff = staff_map.get(staff_id) if staff_id else None
        staff_name = (staff.full_name or staff.username) if staff else "Unassigned"
        max_hours = 0.0
        worst_rank = -1
        lines: list[str] = []
        actions: list[str] = []
        for task in tasks[:8]:
            hours = max((now_ts - task.deadline).total_seconds() / 3600, 0) if task.deadline else 0
            max_hours = max(max_hours, hours)
            is_express = _application_is_express(getattr(task, "application", None))
            stage = overdue_stage(hours=hours, is_express=is_express, priority=str(task.priority or ""))
            rank = {"overdue": 0, "critical": 1, "super_critical": 2}.get(stage, 0)
            if rank > worst_rank:
                worst_rank = rank
            required_action = required_action_for_task(task)
            actions.append(required_action)
            ref = getattr(task.application, "reference_number", "") or f"APP-{task.application_id}"
            lines.append(
                f"- {required_action} · {ref} · {hours:.0f}h overdue"
                f"{' · Express' if is_express else ''}"
            )
        worst_stage = {2: "super_critical", 1: "critical"}.get(worst_rank, "overdue")

        unique_actions = list(dict.fromkeys(actions))
        action_summary = ", ".join(unique_actions[:4])
        extra = f" (+{len(tasks) - 8} more)" if len(tasks) > 8 else ""
        stage_label = overdue_stage_label(worst_stage)
        key = f"sla-breach:staff-overdue:{staff_id or 'unassigned'}"
        active_keys.add(key)
        title = f"{stage_label}: {staff_name} has {len(tasks)} overdue case(s) — {action_summary}"
        message = (
            f"Required action: {action_summary}\n"
            f"Staff: {staff_name}\n"
            f"Overdue cases: {len(tasks)} (longest {max_hours:.1f}h)\n"
            f"Stage: {stage_label}\n\n"
            + "\n".join(lines)
            + extra
        )
        metadata = {
            "notify_staff_id": staff_id,
            "staff_name": staff_name,
            "overdue_count": len(tasks),
            "overdue_hours": round(max_hours, 1),
            "overdue_stage": worst_stage,
            "required_action": action_summary,
            "required_actions": unique_actions,
            "notify_roles": ["admin", "ops_manager"],
            "breach_kind": "staff_overdue",
        }
        alert, created, previous_stage = _create_sla_alert(
            key=key,
            title=title,
            message=message,
            source_reference=staff_name,
            metadata=metadata,
            severity=overdue_severity(worst_stage),
        )
        last_emailed = (alert.metadata or {}).get("last_admin_emailed_at") if isinstance(alert.metadata, dict) else None
        should_email = _should_renotify(
            created=created,
            previous_stage=previous_stage,
            stage=worst_stage,
            last_emailed_at=last_emailed,
            now_ts=now_ts,
        )
        if should_email:
            if not created and alert.status in {"acknowledged", "dismissed", "resolved"}:
                alert.status = "open"
                alert.acknowledged_at = None
                alert.resolved_at = None
                alert.resolved_by = None
                alert.save(update_fields=["status", "acknowledged_at", "resolved_at", "resolved_by", "updated_at"])
            _notify_sla_breach_recipients(
                title=title,
                message=message,
                assigned_staff=None,
                admin_only=True,
            )
            _stamp_emailed(alert, now_ts=now_ts)

    _resolve_alert_keys("sla-breach:staff-overdue:", active_keys)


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

    case_by_ref: dict[str, dict] = {}
    for item in breached_apps:
        ref = str(item.get("reference_number") or item.get("file_number") or "").strip()
        if not ref:
            continue
        case_by_ref[ref] = item

    def _case_label(ref: str) -> str:
        item = case_by_ref.get(ref) or {}
        customer = str(item.get("customer_name") or "").strip()
        if not customer:
            app_id = item.get("application_id")
            app = None
            if app_id:
                app = Application.objects.select_related("user").filter(id=app_id).first()
            elif ref:
                app = Application.objects.select_related("user").filter(reference_number=ref).first()
            customer = _customer_name(app) if app else ""
            if customer and ref in case_by_ref:
                case_by_ref[ref]["customer_name"] = customer
        return f"{customer} ({ref})" if customer else f"File {ref}"

    def _sample_cases(refs: list[str], limit: int = 5) -> list[dict]:
        rows = []
        for ref in refs[:limit]:
            item = case_by_ref.get(ref) or {"reference_number": ref, "file_number": ref}
            customer = str(item.get("customer_name") or "").strip()
            if not customer:
                label = _case_label(ref)
                customer = label.split(" (", 1)[0] if " (" in label and not label.startswith("File ") else ""
            rows.append(
                {
                    "application_id": item.get("application_id"),
                    "file_number": ref,
                    "reference": ref,
                    "reference_number": ref,
                    "customer_name": customer or "Customer",
                    "age_hours": item.get("age_hours"),
                    "threshold_hours": item.get("threshold_hours", threshold_hours),
                }
            )
        return rows

    attribution = build_application_staff_attribution()
    refs_by_staff: dict[int, list[str]] = {}
    unassigned_refs: list[str] = []

    for item in breached_apps:
        ref = item.get("reference_number") or ""
        app_id = item.get("application_id")
        if not app_id:
            app = Application.objects.filter(reference_number=ref).only("id").first()
            app_id = app.id if app else None
            if app_id and ref in case_by_ref:
                case_by_ref[ref]["application_id"] = app_id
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
        sample_cases = _sample_cases(refs)
        sample = ", ".join(_case_label(ref) for ref in refs[:3])
        extra = f" (+{len(refs) - 3} more)" if len(refs) > 3 else ""
        primary_ref = refs[0] if refs else ""
        primary_case = sample_cases[0] if sample_cases else {}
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
        primary_customer = str(primary_case.get("customer_name") or "").strip()
        title = (
            f"Stage SLA breach: {task_name} — {primary_customer} · File {primary_ref}"
            if primary_customer and primary_ref
            else (f"Stage SLA breach: {task_name} — File {primary_ref}" if primary_ref else f"Stage SLA breach ({stage_key})")
        )
        message = (
            f"{len(refs)} of your assigned case(s) exceeded the {stage_alert_name.replace('_', ' ')} SLA "
            f"({threshold_hours}h) in stage {stage_key}.\n"
            f"Task: {task_name}\n"
            f"Cases: {sample}{extra}"
        )
        key = f"sla-breach:stage-staff:{stage_key}:{staff_id}"
        active_keys.add(key)
        metadata = {
            "notify_staff_id": staff_id,
            "staff_name": (staff.full_name or staff.username) if staff else "",
            "stage": stage_key,
            "stage_alert_name": stage_alert_name,
            "breached_references": refs[:10],
            "sample_cases": sample_cases,
            "examples": sample_cases,
            "file_reference": primary_ref,
            "application_reference": primary_ref,
            "file_number": primary_ref,
            "customer_name": primary_customer,
            "application_id": primary_app_id,
            "task_name": task_name,
            "threshold_hours": threshold_hours,
            "notify_roles": ["admin"],
            "breach_kind": "stage_aging",
        }
        _, created, _ = _create_sla_alert(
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
        sample_cases = _sample_cases(unassigned_refs)
        sample = ", ".join(_case_label(ref) for ref in unassigned_refs[:3])
        primary_ref = unassigned_refs[0]
        primary_case = sample_cases[0] if sample_cases else {}
        primary_app_id = next(
            (item.get("application_id") for item in breached_apps if item.get("reference_number") == primary_ref),
            None,
        )
        primary_task = _latest_open_task_for_application(primary_app_id) if primary_app_id else None
        task_fields = _task_notification_fields(primary_task, primary_ref)
        task_name = task_fields.get("task_name") or stage_alert_name.replace("_", " ").title()
        primary_customer = str(primary_case.get("customer_name") or "").strip()
        title = (
            f"Unassigned SLA breach: {task_name} — {primary_customer} · File {primary_ref}"
            if primary_customer
            else f"Unassigned SLA breach: {task_name} — File {primary_ref}"
        )
        message = (
            f"{len(unassigned_refs)} case(s) breached {stage_alert_name.replace('_', ' ')} SLA "
            f"with no assigned staff.\n"
            f"Task: {task_name}\n"
            f"Cases: {sample}"
        )
        key = f"sla-breach:stage-unassigned:{stage_key}"
        active_keys.add(key)
        metadata = {
            "stage": stage_key,
            "stage_alert_name": stage_alert_name,
            "breached_references": unassigned_refs[:10],
            "sample_cases": sample_cases,
            "examples": sample_cases,
            "file_reference": primary_ref,
            "application_reference": primary_ref,
            "file_number": primary_ref,
            "customer_name": primary_customer,
            "application_id": primary_app_id,
            "task_name": task_name,
            "threshold_hours": threshold_hours,
            "notify_roles": ["admin"],
            "breach_kind": "stage_aging_unassigned",
        }
        _, created, _ = _create_sla_alert(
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
