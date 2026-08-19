"""Form review workload task + admin/ops notifications when a case enters Review Pending."""
from __future__ import annotations

import logging
from datetime import timedelta

from django.conf import settings
from core.services.email_delivery_log_service import send_tracked_email
from django.db import transaction
from django.utils import timezone

from core.models import Application, StaffUser, Task
from core.services.task_notification_recipients import (
    filter_emails_by_notification_module,
    resolve_task_related_targets,
)

logger = logging.getLogger(__name__)

PENDING_TASK_STATUSES = ["new", "in_progress", "blocked"]
FORM_REVIEW_SLA_HOURS = 24
FORM_REVIEW_ALERT_TYPE = "form_review_pending"
FORM_REVIEW_NOTIFY_ROLES = ("admin", "ops_manager")
FORM_REVIEW_ASSIGNEE_ROLES = frozenset({"case_processor", "reviewer", "ops_manager"})


def _staff_can_take_form_review(staff: StaffUser | None) -> bool:
    if not staff or not staff.is_active:
        return False
    if str(getattr(staff, "access_scope", "") or "") == "easyfly_only":
        return False
    return str(getattr(staff, "role", "") or "").strip().lower() in FORM_REVIEW_ASSIGNEE_ROLES


def _resolve_form_review_assignee(
    application: Application,
    *,
    submitted_by: StaffUser | None = None,
) -> tuple[StaffUser | None, str]:
    from core.services.task_routing_service import resolve_assignee_for_application, resolve_routed_staff

    routed = resolve_routed_staff(application, task_type="form_review")
    if routed:
        return routed, "routing"

    if _staff_can_take_form_review(submitted_by):
        return submitted_by, "submitted_by"

    previous_form_filling = (
        Task.objects.filter(application=application, task_type="form_filling", assigned_staff__isnull=False)
        .select_related("assigned_staff")
        .order_by("-id")
        .first()
    )
    if previous_form_filling and _staff_can_take_form_review(previous_form_filling.assigned_staff):
        return previous_form_filling.assigned_staff, "form_filling_owner"

    assignee = resolve_assignee_for_application(
        application,
        task_type="form_review",
        roles=["case_processor", "reviewer", "ops_manager"],
    )
    if assignee:
        return assignee, "auto"

    return None, ""


def _assign_form_review_task(
    task: Task,
    application: Application,
    *,
    submitted_by: StaffUser | None = None,
) -> bool:
    if task.assigned_staff_id:
        return False

    from core.services.task_notification_service import notify_staff_task_assigned

    assignee, assignment_source = _resolve_form_review_assignee(application, submitted_by=submitted_by)
    if not assignee:
        return False

    task.assigned_staff = assignee
    task.updated_at = timezone.now()
    task.save(update_fields=["assigned_staff", "updated_at"])
    notify_staff_task_assigned(task, assignment_source=assignment_source or "auto", staff=assignee)
    return True


def _form_review_task_marker(application_id: int, round_key: str) -> str:
    return f"[review_task:form-review:{application_id}:{round_key}]"


def _staff_emails(roles: tuple[str, ...]) -> list[str]:
    return list(
        StaffUser.objects.filter(is_active=True, role__in=roles)
        .exclude(email__isnull=True)
        .exclude(email="")
        .values_list("email", flat=True)
        .distinct()
    )


def _render_email_html(title: str, body_html: str) -> str:
    from core.email_branding import render_email_html

    return render_email_html(title, body_html, footer_tagline="Admin Console")


def _cancel_other_open_form_review_tasks(application: Application, keep_marker: str) -> None:
    now_ts = timezone.now()
    others = Task.objects.filter(
        application=application,
        task_type="form_review",
        status__in=PENDING_TASK_STATUSES,
    ).exclude(description__icontains=keep_marker)
    for task in others:
        notes = (task.completion_notes or "").strip()
        task.completion_notes = (
            f"{notes}\nReplaced by a newer form review task.".strip()
            if notes
            else "Replaced by a newer form review task."
        )
        task.status = "completed"
        task.completed_at = now_ts
        task.updated_at = now_ts
        task.save(update_fields=["completion_notes", "status", "completed_at", "updated_at"])


def notify_form_review_pending(
    application: Application,
    task: Task,
    *,
    submitted_by: StaffUser | None = None,
) -> dict:
    """In-console alert + email to admin and ops manager."""
    from core.models import AdminAlert
    from core.services.task_notification_recipients import apply_targets_to_alert_metadata

    reference = application.reference_number or f"APP-{application.id}"
    file_number = (application.file_number or reference).strip()
    customer = getattr(application.user, "email", "") or "Customer"
    if application.user:
        customer = (
            f"{getattr(application.user, 'first_name', '')} {getattr(application.user, 'last_name', '')}".strip()
            or getattr(application.user, "email", "")
            or "Customer"
        )
    submitted_by_label = ""
    if submitted_by:
        submitted_by_label = (submitted_by.full_name or submitted_by.username or "").strip()

    deadline_label = ""
    if task.deadline:
        deadline_label = timezone.localtime(task.deadline).strftime("%d %b %Y, %H:%M")

    intro = (
        f"{customer}'s application {file_number} ({reference}) was sent to Review Pending"
        f"{f' by {submitted_by_label}' if submitted_by_label else ''}."
    )
    if deadline_label:
        intro += f" Review deadline: {deadline_label}."

    notify_targets = resolve_task_related_targets(application.id, prefer_task=task)
    recipients = filter_emails_by_notification_module(
        list(notify_targets.get("emails") or []),
        "tasks",
    )

    now_ts = timezone.now()
    alert_key = f"form-review-pending:task:{task.id}"
    alert_title = f"Form review required — {file_number}"
    metadata = apply_targets_to_alert_metadata(
        {
            "application_id": application.id,
            "task_id": task.id,
            "file_number": file_number,
            "reference": reference,
            "customer": customer,
            "submitted_by": submitted_by_label or None,
            "deadline_label": deadline_label or None,
            "action_reminder": True,
            "last_staff_emailed_at": now_ts.isoformat(),
        },
        notify_targets,
    )
    alert, created = AdminAlert.objects.get_or_create(
        key=alert_key,
        defaults={
            "alert_type": FORM_REVIEW_ALERT_TYPE,
            "severity": "medium",
            "status": "open",
            "title": alert_title,
            "message": intro,
            "source_reference": reference,
            "metadata": metadata,
            "occurrences": 1,
            "first_seen_at": now_ts,
            "last_seen_at": now_ts,
        },
    )
    if not created:
        alert.alert_type = FORM_REVIEW_ALERT_TYPE
        alert.title = alert_title
        alert.message = intro
        alert.source_reference = reference
        alert.metadata = metadata
        alert.last_seen_at = now_ts
        alert.occurrences = (alert.occurrences or 0) + 1
        if alert.status in {"resolved", "dismissed"}:
            alert.status = "open"
            alert.acknowledged_at = None
            alert.resolved_at = None
            alert.resolved_by = None
        alert.save(
            update_fields=[
                "alert_type",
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

    emailed = 0
    if recipients:
        from core.email_branding import get_frontend_base_url

        frontend_base = get_frontend_base_url()
        plain = (
            f"{intro}\n\n"
            f"Reference: {reference}\n"
            f"File number: {file_number}\n"
            f"Customer: {customer}\n"
            + (f"Submitted by: {submitted_by_label}\n" if submitted_by_label else "")
            + (f"Review deadline: {deadline_label}\n" if deadline_label else "")
            + f"\nAssign and review from Workload: {frontend_base}/admin/workload"
        )
        html = _render_email_html(
            "Form Review Required",
            (
                f"<p>{intro}</p>"
                f"<p><strong>Reference:</strong> {reference}<br/>"
                f"<strong>File number:</strong> {file_number}<br/>"
                f"<strong>Customer:</strong> {customer}"
                + (f"<br/><strong>Submitted by:</strong> {submitted_by_label}" if submitted_by_label else "")
                + (f"<br/><strong>Review deadline:</strong> {deadline_label}" if deadline_label else "")
                + "</p>"
                f'<p><a href="{frontend_base}/admin/workload">Open Workload</a></p>'
            ),
        )
        try:
            emailed = send_tracked_email(
                subject=f"FlyOCI - Form review required ({file_number})",
                message=plain,
                recipient_list=recipients,
                html_message=html,
                recipient_type="staff",
                context_label="form_review_pending",
                application_reference=reference,
                triggered_by=submitted_by_label or "system",
                fail_silently=not settings.DEBUG,
            )
        except Exception as exc:
            logger.warning("Form review pending notification email failed for %s: %s", reference, exc)

    return {
        "task_id": task.id,
        "alert_key": alert_key,
        "emailed": emailed,
        "reference": reference,
    }


def ensure_form_review_task(
    application_id: int,
    *,
    submitted_by: StaffUser | None = None,
) -> Task | None:
    """
    Create one open form_review task when staff sends a case to Review Pending.
    Assigns to routing / workload rules, else the submitter or form-filling owner.
    """
    with transaction.atomic():
        application = (
            Application.objects.select_for_update()
            .select_related("service", "user")
            .filter(id=application_id)
            .first()
        )
        if not application:
            return None

        round_key = f"pending-{int(timezone.now().timestamp())}"
        task_marker = _form_review_task_marker(application.id, round_key)

        existing = (
            Task.objects.filter(
                application=application,
                task_type="form_review",
                status__in=PENDING_TASK_STATUSES,
            )
            .order_by("-id")
            .first()
        )
        if existing:
            _assign_form_review_task(existing, application, submitted_by=submitted_by)
            return existing

        _cancel_other_open_form_review_tasks(application, task_marker)

        now_ts = timezone.now()
        deadline = now_ts + timedelta(hours=FORM_REVIEW_SLA_HOURS)
        deadline_label = timezone.localtime(deadline).strftime("%Y-%m-%d %H:%M")
        service_name = (
            getattr(getattr(application, "service", None), "service_name", "")
            or getattr(application, "service_type", "")
            or "Application"
        )

        description = (
            f"{task_marker} Case {application.reference_number}: Form review required "
            f"({service_name}). Review completed form and documents before submission approval. "
            f"Review within {FORM_REVIEW_SLA_HOURS}h. Deadline: {deadline_label}."
        )

        from core.services.task_notification_service import notify_staff_task_assigned

        assignee, assignment_source = _resolve_form_review_assignee(application, submitted_by=submitted_by)

        task = Task.objects.create(
            application=application,
            assigned_staff=assignee,
            created_by=application.user,
            task_type="form_review",
            description=description,
            status="new",
            priority="high",
            deadline=deadline,
            sla_hours=FORM_REVIEW_SLA_HOURS,
        )
        if assignee:
            notify_staff_task_assigned(task, assignment_source=assignment_source, staff=assignee)

        audit_logs = application.audit_logs if isinstance(application.audit_logs, list) else []
        audit_logs.append(
            {
                "action": "form_review_task_created",
                "actor": f"staff:{submitted_by.username}" if submitted_by else "system",
                "timestamp": now_ts.isoformat(),
                "metadata": {
                    "marker": round_key,
                    "task_id": task.id,
                    "deadline": deadline.isoformat(),
                },
            }
        )
        application.audit_logs = audit_logs
        application.save(update_fields=["audit_logs", "updated_at"])

    notify_form_review_pending(application, task, submitted_by=submitted_by)
    return task
