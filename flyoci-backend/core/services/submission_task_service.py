"""Submission workload task + admin/ops notifications when a case is Ready for Submission."""
from __future__ import annotations

import logging
from datetime import timedelta

from django.conf import settings
from core.services.email_delivery_log_service import send_tracked_email
from django.db import transaction
from django.utils import timezone

from core.models import AdminAlert, Application, StaffUser, Task
from core.services.task_notification_recipients import (
	apply_targets_to_alert_metadata,
	filter_emails_by_notification_module,
	resolve_task_related_targets,
)

logger = logging.getLogger(__name__)

PENDING_TASK_STATUSES = ["new", "in_progress", "blocked"]
SUBMISSION_SLA_HOURS = 48
SUBMISSION_ALERT_TYPE = "submission_ready"
SUBMISSION_NOTIFY_ROLES = ("admin", "ops_manager")


def _submission_task_marker(application_id: int, round_key: str) -> str:
	return f"[review_task:submission:{application_id}:{round_key}]"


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


def notify_submission_ready(
	application: Application,
	task: Task,
	*,
	approved_by: StaffUser | None = None,
) -> dict:
	"""In-console alert + email to admin and ops manager."""
	reference = application.reference_number or f"APP-{application.id}"
	file_number = (application.file_number or reference).strip()
	customer = getattr(application.user, "email", "") or "Customer"
	if application.user:
		customer = (
			f"{getattr(application.user, 'first_name', '')} {getattr(application.user, 'last_name', '')}".strip()
			or getattr(application.user, "email", "")
			or "Customer"
		)
	approved_by_label = ""
	if approved_by:
		approved_by_label = (approved_by.full_name or approved_by.username or "").strip()

	deadline_label = ""
	if task.deadline:
		deadline_label = timezone.localtime(task.deadline).strftime("%d %b %Y, %H:%M")

	intro = (
		f"Case {file_number} ({reference}) is ready for submission"
		f"{f' — approved by {approved_by_label}' if approved_by_label else ''}."
	)
	if deadline_label:
		intro += f" Submit by: {deadline_label}."

	notify_targets = resolve_task_related_targets(application.id, prefer_task=task)
	recipients = filter_emails_by_notification_module(
		list(notify_targets.get("emails") or []),
		"tasks",
	)

	alert_key = f"submission-ready:task:{task.id}"
	alert_title = f"Submission required — {file_number}"
	now_ts = timezone.now()
	metadata = apply_targets_to_alert_metadata(
		{
			"application_id": application.id,
			"task_id": task.id,
			"file_number": file_number,
			"reference": reference,
			"customer": customer,
			"approved_by": approved_by_label or None,
			"deadline_label": deadline_label or None,
			"action_reminder": True,
			"last_staff_emailed_at": now_ts.isoformat(),
		},
		notify_targets,
	)
	alert, created = AdminAlert.objects.get_or_create(
		key=alert_key,
		defaults={
			"alert_type": SUBMISSION_ALERT_TYPE,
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
		alert.alert_type = SUBMISSION_ALERT_TYPE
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
			+ (f"Approved by: {approved_by_label}\n" if approved_by_label else "")
			+ (f"Submission deadline: {deadline_label}\n" if deadline_label else "")
			+ f"\nOpen Workload: {frontend_base}/admin/workload"
		)
		html = _render_email_html(
			"Submission Required",
			(
				f"<p>{intro}</p>"
				f"<p><strong>Reference:</strong> {reference}<br/>"
				f"<strong>File number:</strong> {file_number}<br/>"
				f"<strong>Customer:</strong> {customer}"
				+ (f"<br/><strong>Approved by:</strong> {approved_by_label}" if approved_by_label else "")
				+ (f"<br/><strong>Submission deadline:</strong> {deadline_label}" if deadline_label else "")
				+ "</p>"
				f'<p><a href="{frontend_base}/admin/workload">Open Workload</a></p>'
			),
		)
		try:
			emailed = send_tracked_email(
				subject=f"FlyOCI - Submission required ({file_number})",
				message=plain,
				recipient_list=recipients,
				html_message=html,
				recipient_type="staff",
				context_label="submission_ready",
				application_reference=reference,
				triggered_by=approved_by_label or "system",
				fail_silently=not settings.DEBUG,
			)
		except Exception as exc:
			logger.warning("Submission ready notification email failed for %s: %s", reference, exc)

	return {"alert_key": alert_key, "emailed": emailed, "reference": reference}


def ensure_submission_task(
	application_id: int,
	*,
	approved_by: StaffUser | None = None,
) -> Task | None:
	"""
	Create one open submission task when admin moves a case to READY_FOR_SUBMISSION.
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

		round_key = f"ready-{int(timezone.now().timestamp())}"
		task_marker = _submission_task_marker(application.id, round_key)

		existing = (
			Task.objects.filter(
				application=application,
				task_type="submission",
				status__in=PENDING_TASK_STATUSES,
			)
			.order_by("-id")
			.first()
		)
		if existing:
			return existing

		now_ts = timezone.now()
		deadline = now_ts + timedelta(hours=SUBMISSION_SLA_HOURS)
		deadline_label = timezone.localtime(deadline).strftime("%Y-%m-%d %H:%M")
		description = (
			f"{task_marker} Case {application.reference_number}: Submit application to government/portal. "
			f"Submit within {SUBMISSION_SLA_HOURS}h. Deadline: {deadline_label}."
		)

		from core.services.task_routing_service import resolve_assignee_for_application, resolve_routed_staff
		from core.services.task_notification_service import notify_staff_task_assigned

		routed = resolve_routed_staff(application, task_type="submission")
		assignee = resolve_assignee_for_application(
			application,
			task_type="submission",
			roles=["case_processor", "reviewer", "ops_manager"],
		)
		assignment_source = "routing" if routed and assignee and routed.id == assignee.id else "auto"

		task = Task.objects.create(
			application=application,
			assigned_staff=assignee,
			created_by=application.user,
			task_type="submission",
			description=description,
			status="new",
			priority="high",
			deadline=deadline,
			sla_hours=SUBMISSION_SLA_HOURS,
		)
		if assignee:
			notify_staff_task_assigned(task, assignment_source=assignment_source, staff=assignee)

		audit_logs = application.audit_logs if isinstance(application.audit_logs, list) else []
		audit_logs.append(
			{
				"action": "submission_task_created",
				"actor": f"staff:{approved_by.username}" if approved_by else "system",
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

	notify_submission_ready(application, task, approved_by=approved_by)
	return task

