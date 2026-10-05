from datetime import datetime, timedelta
import base64
import hashlib
from decimal import Decimal
from html import escape
import calendar
import logging
import math
from collections import Counter
from urllib.parse import quote
from pathlib import Path
import secrets
import random
import re
import threading
from uuid import uuid4

from django.contrib.auth import authenticate
from django.contrib.auth.models import User as AuthUser
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.cache import cache
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Avg, Case, Count, IntegerField, Max, OuterRef, Prefetch, Q, Subquery, Sum, When
from django.db.models.functions import TruncDate, TruncMonth
from django.http import HttpResponse
from django.utils import timezone
from django.conf import settings
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from core.serializers import (
	AdminAlertSerializer,
	AdminAlertStatusUpdateSerializer,
	EasyFlyBookingSerializer,
	EasyFlyPaymentLedgerSerializer,
	EasyFlyStaffRevenueEntrySerializer,
	AdminPassportRenewalSetQuoteSerializer,
	ApplicationSerializer,
	AuditFindingSerializer,
	AuditPaymentCreateOrderSerializer,
	AuditSkipSerializer,
	AuditPaymentVerifySerializer,
	AuditReportSerializer,
	AuthUserMeSerializer,
	CookieConsentCreateSerializer,
	CookieConsentSerializer,
	DocumentAuditSerializer,
	DocumentChecklistItemSerializer,
	DocumentSerializer,
	FullPaymentCreateOrderSerializer,
	FullPaymentSerializer,
	CartFullPaymentCreateOrderSerializer,
	CartFullPaymentSerializer,
	PassportCaseQuoteDetailSerializer,
	PassportRenewalQuoteDetailSerializer,
	PassportRenewalQuotePaymentSerializer,
	PassportRenewalRequestSerializer,
	OrderSerializer,
	RegisterSerializer,
	ServiceSerializer,
	StaffAdminLoginSerializer,
	StaffUserCreateSerializer,
	StaffUserPublicSerializer,
	StaffUserUpdateSerializer,
	SupportTicketSerializer,
	TaskListSerializer,
	TaskSerializer,
		TestimonialCreateSerializer,
	TestimonialSerializer,
)
from core.encryption import encrypt_text_aes256
import core.services.task_assignment_service as task_assignment_service
from core.services.staff_revenue_service import (
	calculate_staff_revenue_metrics,
	calculate_staff_revenue_dashboard,
	full_payment_amount_major,
	paid_order_application_ids,
	format_day_chart_label,
	format_month_chart_label,
	build_service_revenue_breakdown,
)
from core.services.team_performance_service import build_staff_team_performance, resolve_team_period
from core.services.sla_notification_service import (
	notify_application_stage_sla_breaches,
	process_overdue_task_sla_notifications,
)
from core.services.task_notification_service import (
	notify_admins_task_status_change,
	notify_staff_task_assigned,
)
from core.models import (
	ActivityLog,
	AdminAlert,
	Application,
	AuditFinding,
	AuditReport,
	ComboGroup,
	CookieConsent,
	EasyFlyBooking,
	EasyFlyPassenger,
	EasyFlyPaymentLedger,
	EasyFlyStaffRevenueEntry,
	Document,
	Order,
	Lead,
	Service,
	StaffAccuracySnapshot,
	StaffAuditLog,
	StaffLoginAttempt,
	StaffPerformanceLog,
	StaffUser,
	StaffInternalMessage,
	SupportTicket,
	Task,
	TaskReassignRequest,
	Testimonial,
	User,
	TeamPerformance,
)
from core.currency_helper import to_major_units, to_minor_units
from core.stripe_helper import (
	build_stripe_return_urls,
	create_stripe_checkout_session,
	retrieve_stripe_checkout_session,
	verify_stripe_checkout_session,
)
from core.auth import FlexibleApplicationJWTAuthentication, IdleTimeoutJWTAuthentication, StaffJWTAuthentication, StaffRolePermission
from core.staff_case_access import (
	STAFF_CASE_MANAGER_ROLES,
	STAGE_TASK_TYPES,
	assigned_application_ids_for_staff,
	filter_applications_for_staff,
	filter_tasks_for_staff_case_owner,
	normalize_staff_role,
	staff_can_access_application,
	staff_can_access_task,
	staff_can_advance_kanban_stage,
	staff_can_mark_stage_completed,
	staff_is_case_manager,
	staff_requires_case_isolation,
)
from core.services.alert_service import get_critical_alerts_count, get_open_alerts_count
from core.services.lead_service import notify_lead_converted
from core.services.passport_quote_service import (
	notify_admin_quote_needed,
	notify_customer_quote_ready,
	resolve_passport_followup_alert,
)
from core.services.otp_service import (
	create_staff_otp,
	has_sensitive_action_confirmation,
	mark_sensitive_action_confirmed,
	consume_sensitive_action_confirmation,
	verify_staff_otp,
)
from core.services.security_service import (
	clear_staff_auto_logout,
	create_security_breach_alert,
	get_staff_last_activity,
	is_staff_auto_logged_out,
	register_failed_staff_login,
	reset_failed_staff_logins,
	unlock_staff_account,
	record_staff_activity,
	scan_idle_staff,
)
from core.utils.alert_formatters import format_notification_message, get_alert_type_label
from core.admin_console_api import _get_staff_notification_prefs
from core.admin_console_config import (
	AUDIT_ACTION_TO_NOTIFICATION_MODULE,
	alert_notification_module,
	notification_module_enabled,
)
from core.accuracy import (
	calculate_accuracy_score,
	calculate_rank_for_period,
	list_all_staff_accuracy,
	log_staff_performance_action,
	mark_previous_actions_inaccurate_for_staff_error,
)


TRACK_STAGE_ORDER = [
	"registered",
	"email_confirmed",
	"paid",
	"audit_pending",
	"docs_received",
	"correction_requested",
	"in_preparation",
	"submitted",
	"decision_received",
	"closed",
]

STAFF_NOTIFICATION_ROLE_ORDER = ["support_agent", "reviewer", "case_processor", "ops_manager", "admin"]
OPS_MANAGER_DEFAULT_ALERT_TYPES = {
	"sla_breach",
	"payment_pending",
	"correction",
	"follow_up_required",
	"lead_converted",
	"staff_idle",
	"staff_leave_express",
	"task_reassign_pending",
	"staff_help_needed",
	"task_activity",
}

STAFF_MAX_FAILED_ATTEMPTS = 5
STAFF_LOCKOUT_MINUTES = 30
STAFF_RESET_LINK_EXPIRY_MINUTES = 30
ALERT_BREACH_HOURS_THRESHOLD = 72
PENDING_TASK_STATUSES = ["new", "in_progress", "blocked"]

DEFAULT_SLA_STAGE_ALERT_HOURS = {
	"oci": {"audit": 4, "document_review": 24, "submission": 48},
	"passport": {"audit": 4, "document_review": 24, "submission": 48},
	"evisa": {"audit": 4, "document_review": 24, "submission": 48},
}

DEFAULT_CORRECTION_REMINDER_HOURS = {
	"oci": [24, 48, 72],
	"passport": [24, 48, 72],
	"evisa": [24, 48, 72],
}

DOC_MIN_SIZE_BYTES = 30 * 1024
DOC_MIN_DIMENSION_PX = 600
DOC_MAX_ASPECT_RATIO = 2.2
DOC_MIN_ASPECT_RATIO = 0.45
DOC_MIN_EDGE_VARIANCE = 12.0

TRACK_STAGE_LABELS = {
	"registered": "Registered",
	"email_confirmed": "Email Confirmed",
	"paid": "Payment Confirmed",
	"audit_pending": "Assessment Pending",
	"docs_received": "Documents Received",
	"initial_review": "Quote Preparation",
	"correction_requested": "Correction Requested",
	"in_preparation": "In Preparation",
	"submitted": "Submitted",
	"decision_received": "Decision Received",
	"closed": "Closed",
}

TRACK_LATEST_UPDATE_MESSAGES = {
	"registered": "Your application has been registered. Please verify your email to continue.",
	"email_confirmed": "Your email is verified. Please complete payment to proceed.",
	"paid": "Payment confirmed. Please upload the required documents.",
	"audit_pending": "Assessment is pending review by our team.",
	"docs_received": "Documents received. Our team is reviewing your file.",
	"correction_requested": "Corrections requested. Please upload corrected documents and resubmit for review.",
	"in_preparation": "Your application is being prepared for submission.",
	"submitted": "Your application has been submitted to the authorities.",
	"decision_received": "A decision has been received from the authorities.",
	"closed": "Your application is closed. Thank you for using FlyOCI.",
}

SIGNUP_OTP_EXPIRY_MINUTES = getattr(settings, "OTP_EXPIRY_MINUTES", 10)
AUDIT_COMMON_MISTAKES = {
    "passport": "Make sure the bio page is fully visible, in focus, and free from glare.",
    "proof_of_address": "Use a recent proof of address with the full address visible.",
    "photograph": "Use a clear, compliant photo with a plain background.",
    "old_oci": "Include the full OCI card or reference copy without cropped edges.",
    "signature": "Upload a clean signature scan with no shadows or skew.",
    "birth_certificate": "Provide a legible certified copy with matching names and dates.",
    "marriage_certificate": "Upload the full certificate, including translation if needed.",
    "divorce_decree": "Ensure the decree is complete and readable on every page.",
    "affidavit": "Include all pages and signature sections clearly.",
    "apostille": "Use the full apostilled document rather than a partial scan.",
    "other": "Upload the clearest complete version of the document.",
}

logger = logging.getLogger(__name__)


def _audit_currency() -> str:
	return getattr(settings, "AUDIT_CURRENCY", "GBP")


def _sla_stage_alert_hours() -> dict:
	configured = getattr(settings, "SLA_STAGE_ALERT_HOURS", None)
	if not isinstance(configured, dict):
		return DEFAULT_SLA_STAGE_ALERT_HOURS

	merged: dict = {}
	for category, defaults in DEFAULT_SLA_STAGE_ALERT_HOURS.items():
		incoming = configured.get(category, {}) if isinstance(configured.get(category, {}), dict) else {}
		merged[category] = {
			"audit": int(incoming.get("audit", defaults["audit"])),
			"document_review": int(incoming.get("document_review", defaults["document_review"])),
			"submission": int(incoming.get("submission", defaults["submission"])),
		}
	return merged


def _service_alert_category(app: Application) -> str:
	service_type = (getattr(getattr(app, "service", None), "service_type", "") or "").strip().lower()
	if service_type.startswith("evisa"):
		return "evisa"
	if "passport" in service_type:
		return "passport"
	return "oci"


def _stage_alert_threshold_hours(app: Application, stage_alert_name: str) -> int:
	category = _service_alert_category(app)
	thresholds = _sla_stage_alert_hours()
	per_category = thresholds.get(category, thresholds.get("oci", DEFAULT_SLA_STAGE_ALERT_HOURS["oci"]))
	default_value = DEFAULT_SLA_STAGE_ALERT_HOURS["oci"].get(stage_alert_name, ALERT_BREACH_HOURS_THRESHOLD)
	return max(int(per_category.get(stage_alert_name, default_value)), 1)


def _correction_reminder_hours(app: Application) -> list[int]:
	configured = getattr(settings, "CORRECTION_REMINDER_HOURS", None)
	category = _service_alert_category(app)
	if not isinstance(configured, dict):
		return DEFAULT_CORRECTION_REMINDER_HOURS.get(category, [24, 48, 72])

	per_category = configured.get(category, DEFAULT_CORRECTION_REMINDER_HOURS.get(category, [24, 48, 72]))
	if not isinstance(per_category, list):
		return DEFAULT_CORRECTION_REMINDER_HOURS.get(category, [24, 48, 72])

	normalized = []
	for value in per_category:
		try:
			normalized.append(max(int(value), 1))
		except (TypeError, ValueError):
			continue
	if not normalized:
		return DEFAULT_CORRECTION_REMINDER_HOURS.get(category, [24, 48, 72])
	return sorted(set(normalized))


def _stage_reference_time(app: Application, stage_key: str):
	if stage_key == "audit_pending":
		return app.audit_fee_paid_at or app.updated_at or app.created_at
	if stage_key == "docs_received":
		return app.last_reuploaded_at or app.updated_at or app.created_at
	if stage_key == "submitted":
		return app.submission_date or app.updated_at or app.created_at
	return app.updated_at or app.created_at


def _ops_manager_emails() -> list[str]:
	return list(
		StaffUser.objects.filter(is_active=True, role="ops_manager")
		.exclude(email__isnull=True)
		.exclude(email="")
		.values_list("email", flat=True)
	)


def _applicant_name(application: Application) -> str:
	from core.utils.customer_name import resolve_application_customer_name

	return resolve_application_customer_name(application) or "Customer"


def _send_ops_manager_alert_email(subject: str, message: str) -> None:
	recipients = _ops_manager_emails()
	if not recipients:
		fallback = (getattr(settings, "DEFAULT_OPS_EMAIL", "") or "").strip()
		if fallback:
			recipients = [fallback]
	if not recipients:
		return
	try:
		send_mail(
			subject=subject,
			message=message,
			from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
			recipient_list=recipients,
			html_message=_render_email_html(
				title=subject,
				body_html="<p>" + message.replace("\n", "</p><p>") + "</p>",
			),
			fail_silently=not settings.DEBUG,
		)
	except Exception as exc:
		logger.warning("Failed to notify ops manager: %s", exc)


def _one_time_alert(
	*,
	key: str,
	alert_type: str,
	severity: str,
	title: str,
	message: str,
	source_reference: str = "",
	metadata: dict | None = None,
) -> AdminAlert:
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
			"metadata": metadata or {},
			"occurrences": 1,
			"first_seen_at": now_ts,
			"last_seen_at": now_ts,
		},
	)
	if created:
		return alert

	if alert.status == "resolved":
		alert.status = "open"
		alert.severity = severity
		alert.title = title
		alert.message = message
		alert.source_reference = source_reference
		alert.metadata = metadata or {}
		alert.last_seen_at = now_ts
		alert.acknowledged_at = None
		alert.resolved_at = None
		alert.resolved_by = None
		alert.save(
			update_fields=[
				"status",
				"severity",
				"title",
				"message",
				"source_reference",
				"metadata",
				"last_seen_at",
				"acknowledged_at",
				"resolved_at",
				"resolved_by",
				"updated_at",
			]
		)
	return alert


def _audit_log_contains_action(app: Application, action_name: str, marker: str = "") -> bool:
	audit_logs = app.audit_logs if isinstance(getattr(app, "audit_logs", []), list) else []
	for entry in audit_logs:
		if not isinstance(entry, dict):
			continue
		if str(entry.get("action") or "").strip().lower() != action_name:
			continue
		if not marker:
			return True
		metadata = entry.get("metadata") if isinstance(entry.get("metadata"), dict) else {}
		if str(metadata.get("marker") or "").strip() == marker:
			return True
	return False


def _current_correction_marker(app: Application) -> str:
	if app.correction_requested_at:
		return app.correction_requested_at.isoformat()
	return "initial"


def _build_service_payment_url(app: Application) -> str:
	"""Deep-link to the customer payment page (Stripe checkout), not the dashboard home."""
	ref = (app.reference_number or "").strip()
	if not ref:
		return "/dashboard"
	return f"/dashboard/payment?reference={quote(ref)}"


def _build_service_upload_url(app: Application) -> str:
	"""Deep-link customers to the correct service upload / resume page."""
	service_type = (
		getattr(getattr(app, "service", None), "service_type", "")
		or getattr(app, "service_type", "")
		or ""
	).strip().lower().replace("-", "_").replace(" ", "_")
	ref = (app.reference_number or "").strip()
	case_key = (app.file_number or app.reference_number or "").strip()

	if service_type.startswith("evisa") or "evisa" in service_type:
		return f"/indian-e-visa/upload?case={quote(case_key)}"

	# Passport renewal and catalog services resume inside document-audit with service context.
	params: list[str] = []
	if ref:
		params.append(f"reference={quote(ref)}")
		params.append("resume=1")
	if service_type:
		params.append(f"service={quote(service_type)}")
	query = "&".join(params)
	return f"/dashboard/document-audit?{query}" if query else "/dashboard/document-audit?start=1"


def _payment_upload_link(application: Application) -> str:
	from core.email_branding import get_frontend_base_url

	frontend_base = get_frontend_base_url()
	return f"{frontend_base}{_build_service_payment_url(application)}"


def _send_payment_confirmed_upload_email(application: Application) -> None:
	from core.email_branding import format_email_datetime, format_email_money, get_frontend_base_url
	from core.services.staff_revenue_service import full_payment_amount_major

	frontend_base = get_frontend_base_url()
	upload_link = f"{frontend_base}{_build_service_upload_url(application)}"

	currency = _audit_currency()
	file_number = (application.file_number or application.reference_number or "").strip() or "—"
	reference = (application.reference_number or "").strip() or "—"
	service_name = getattr(getattr(application, "service", None), "service_name", None) or "your service"
	customer_name = (
		f"{getattr(application.user, 'first_name', '')} {getattr(application.user, 'last_name', '')}".strip()
		or (getattr(application.user, "email", "") or "there")
	)

	service_total_pence = int(application.service_total_pence or 0)
	audit_credit_pence = int(application.audit_credit_pence or 0)
	if service_total_pence <= 0 and getattr(application, "quote_amount_pence", None):
		service_total_pence = int(application.quote_amount_pence or 0)
	if service_total_pence <= 0 and getattr(application, "quoted_fee", None) is not None:
		try:
			service_total_pence = int(to_minor_units(application.quoted_fee, currency))
		except Exception:
			service_total_pence = 0

	amount_paid_major = full_payment_amount_major(application)
	if amount_paid_major <= 0 and service_total_pence > 0:
		amount_paid_major = to_major_units(max(service_total_pence - audit_credit_pence, 0), currency)

	amount_paid_label = format_email_money(amount_paid_major, currency=currency)
	service_total_label = format_email_money(to_major_units(service_total_pence, currency), currency=currency)
	credit_label = (
		format_email_money(to_major_units(audit_credit_pence, currency), currency=currency)
		if audit_credit_pence > 0
		else ""
	)
	payment_id = (application.full_payment_id or "").strip() or "—"
	paid_at = format_email_datetime(getattr(application, "payment_confirmed_at", None) or timezone.now())

	is_express = _application_is_express(application)
	plan_label = _fee_plan_email_label(application)
	plain_lines = [
		f"Hi {customer_name},",
		"",
		(
			f"Your Express payment for {service_name} is confirmed. Thank you."
			if is_express
			else f"Your payment for {service_name} is confirmed. Thank you."
		),
		"",
		f"File number: {file_number}",
		f"Reference: {reference}",
		f"Service: {service_name}",
	]
	if plan_label:
		plain_lines.append(f"Fee plan: {plan_label}")
	plain_lines.append(f"Service fee: {service_total_label}")
	if credit_label:
		plain_lines.append(f"Assessment credit: -{credit_label}")
	plain_lines.extend(
		[
			f"Amount paid: {amount_paid_label}",
			f"Payment ID: {payment_id}",
			f"Paid at: {paid_at}",
			"",
			"Please upload your documents using the link below.",
			f"Upload documents: {upload_link}",
			"",
			"FlyOCI",
		]
	)
	plain = "\n".join(plain_lines)

	detail_rows = [
		("File number", file_number, True),
		("Reference", reference, False),
		("Service", service_name, False),
	]
	if plan_label:
		detail_rows.append(("Fee plan", plan_label, True))
	detail_rows.append(("Service fee", service_total_label, False))
	if credit_label:
		detail_rows.append(("Assessment credit", f"-{credit_label}", False))
	detail_rows.extend(
		[
			("Amount paid", amount_paid_label, True),
			("Payment ID", payment_id, False),
			("Paid at", paid_at, False),
		]
	)

	row_html = []
	for index, (label, value, emphasize) in enumerate(detail_rows):
		border = "" if index == 0 else "border-top:1px solid #e8f0f8;"
		value_style = (
			"font-size:18px;font-weight:800;color:#0f7ee8;"
			if label == "Amount paid"
			else ("font-size:15px;font-weight:700;color:#041020;" if emphasize else "font-size:15px;font-weight:600;color:#041020;")
		)
		row_html.append(
			f'<tr>'
			f'<td style="padding:12px 16px;background:#f7fbff;font-size:13px;color:#627d98;width:42%;{border}">{escape(label)}</td>'
			f'<td style="padding:12px 16px;{value_style}{border}">{escape(str(value))}</td>'
			f"</tr>"
		)

	body_html = f"""
		<p>Hi {escape(customer_name)},</p>
		<p>Your {"Express payment" if is_express else "payment"} for <strong>{escape(service_name)}</strong> is confirmed. Thank you.</p>
		<table cellpadding="0" cellspacing="0" style="width:100%;margin:20px 0;border:1px solid #dce7f8;border-radius:12px;overflow:hidden;">
		  {"".join(row_html)}
		</table>
		<p style="margin:0;font-size:13px;color:#627d98;">Please upload your required documents to continue processing your application.</p>
	"""

	_send_application_email(
		application,
		subject=f"FlyOCI — {'Express payment' if is_express else 'Payment'} confirmed · {file_number} · {amount_paid_label}",
		message=plain,
		html_message=_render_email_html(
			title="Express Payment Confirmed" if is_express else "Payment Confirmed",
			body_html=body_html,
			cta_label="Upload Documents",
			cta_url=upload_link,
		),
	)


def _queue_payment_confirmed_upload_email(application: Application) -> None:
	"""Send the payment email after the DB commit so Stripe verify is not blocked by SMTP."""
	pk = getattr(application, "pk", None)
	if not pk:
		return

	def _send():
		try:
			app = Application.objects.select_related("user", "service").filter(pk=pk).first()
			if app:
				_send_payment_confirmed_upload_email(app)
		except Exception:
			logger.exception("Payment confirmation email failed for application %s", pk)
		finally:
			from django.db import connections
			connections.close_all()

	def _start():
		threading.Thread(target=_send, daemon=True, name=f"pay-email-{pk}").start()

	if transaction.get_connection().in_atomic_block:
		transaction.on_commit(_start)
	else:
		_start()


def _send_submitted_confirmation_email(application: Application) -> None:
	if _audit_log_contains_action(application, "submitted_to_govt_email_sent"):
		return
	service_name = _application_service_label(application)
	_send_step_confirmation_email(
		application,
		step_title="Application Submitted to Government",
		step_body=(
			f"Your {service_name} application has been submitted to the government authorities. "
			"We will update you when there is progress."
		),
		cta_label="Track application",
		cta_path="/dashboard",
	)
	_append_audit_log(application, action="submitted_to_govt_email_sent", actor="system")
	application.save(update_fields=["audit_logs", "updated_at"])


def _send_final_download_email(application: Application) -> None:
	if _audit_log_contains_action(application, "final_document_email_sent"):
		return
	service_name = _application_service_label(application)
	_send_step_confirmation_email(
		application,
		step_title="Final Documents Ready",
		step_body=(
			f"Your final documents for {service_name} are ready to download from your dashboard."
		),
		cta_label="Download Documents",
		cta_path="/dashboard",
	)
	_append_audit_log(application, action="final_document_email_sent", actor="system")
	application.save(update_fields=["audit_logs", "updated_at"])


def _send_correction_requested_email(application: Application, reminder_hours: int = 0) -> None:
	findings = _normalize_flagged_documents(application)
	findings_lines = []
	for item in findings:
		doc_label = str(item.get("document_name") or item.get("document_type") or "Document").strip()
		reason = str(item.get("issue_reason") or "Needs correction").strip()
		action = str(item.get("required_action") or "Please re-upload corrected document.").strip()
		findings_lines.append(f"- {doc_label}: {reason} | Action: {action}")
	findings_text = "\n".join(findings_lines) if findings_lines else "- Please re-upload the requested documents."

	if reminder_hours <= 0:
		subject_title = "Correction Requested"
		header_text = "Please re-upload the following missing/rejected documents:"
	elif reminder_hours < 72:
		subject_title = f"Reminder: Re-upload Pending ({reminder_hours}h)"
		header_text = "Reminder: the following documents are still pending re-upload:"
	else:
		subject_title = "Final Notice: Re-upload Required"
		header_text = "Final notice: the following documents are still pending re-upload:"

	from core.email_branding import get_frontend_base_url

	service_name = _application_service_label(application)
	customer_name = _application_customer_name(application)
	detail_rows = _application_email_detail_rows(application)
	upload_link = f"{get_frontend_base_url()}{_build_service_upload_url(application)}"
	_send_application_email(
		application,
		subject=f"FlyOCI - {subject_title} · {service_name}",
		message=(
			f"Hi {customer_name},\n\n"
			f"{header_text}\n"
			f"{findings_text}\n\n"
			f"{_application_details_plain(detail_rows)}\n\n"
			f"Upload link: {upload_link}\n\n"
			"FlyOCI"
		),
		html_message=_render_email_html(
			title=subject_title,
			body_html=(
				f"<p>Hi {escape(customer_name)},</p>"
				f"<p>{escape(header_text)}</p>"
				f"<pre style=\"white-space:pre-wrap;background:#f7fbff;padding:12px;border-radius:10px;border:1px solid #dce7f8;\">{escape(findings_text)}</pre>"
				f"{_application_details_html(detail_rows)}"
			),
			cta_label="Upload Corrected Documents",
			cta_url=upload_link,
		),
	)



def _ensure_review_task_and_ops_notification(application: Application) -> None:
	required_types = set(_required_audit_document_types(application))
	uploaded_types = set(application.documents.values_list("document_type", flat=True))
	if not required_types.issubset(uploaded_types):
		return

	marker = _current_correction_marker(application)
	if _audit_log_contains_action(application, "upload_bundle_completed", marker):
		return

	now_ts = timezone.now()
	deadline = now_ts + timedelta(hours=24)

	# Keep review ownership with the current case owner whenever possible.
	assignee = _resolve_case_ops_owner(application, include_fallback=False)
	if not assignee:
		from core.services.task_routing_service import resolve_assignee_for_application

		assignee = resolve_assignee_for_application(
			application,
			task_type="document_review",
			roles=["case_processor", "reviewer", "ops_manager"],
		)
	if not assignee:
		assignee = _fallback_operational_staff(["case_processor", "reviewer", "ops_manager"])
	from core.services.task_assignment_service import staff_can_own_cases

	if not staff_can_own_cases(assignee):
		assignee = _fallback_operational_staff(["case_processor", "reviewer", "ops_manager"])
	if not staff_can_own_cases(assignee):
		return

	assignee_label = assignee.username if assignee else "ops-team"

	_task_description = (
		f"Review uploaded documents within 24 hours. Assigned ops: {assignee_label}. Marker: {marker}"
	)
	_create_task_with_required_fields(
		application=application,
		assigned_staff=assignee,
		task_type="document_review",
		description=_task_description,
		status="new",
		priority="high",
		deadline=deadline,
		sla_hours=24,
	)

	if assignee and assignee.email:
		try:
			send_mail(
				subject="FlyOCI - Document Review Task Created",
				message=(
					f"Reference number: {application.reference_number}\n"
					f"Assigned ops user: {assignee.username}\n"
					"Customer finished document upload. Review due in 24 hours."
				),
				from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
				recipient_list=[assignee.email],
				html_message=_render_email_html(
					title="Document Review Task Created",
					body_html=(
						f"<p>Reference number: <strong>{application.reference_number}</strong></p>"
						f"<p>Assigned ops user: <strong>{assignee.username}</strong></p>"
						"<p>Customer finished document upload. Review due in 24 hours.</p>"
					),
				),
				fail_silently=not settings.DEBUG,
			)
		except Exception as exc:
			logger.warning("Failed to notify assigned ops user for %s: %s", application.reference_number, exc)

	_append_audit_log(
		application,
		action="upload_bundle_completed",
		actor="system",
		metadata={"marker": marker, "deadline": deadline.isoformat(), "assigned_ops": assignee_label},
	)
	application.save(update_fields=["audit_logs", "updated_at"])
	_send_step_confirmation_email(
		application,
		step_title="Documents Received",
		step_body=(
			f"We have received your uploaded documents for {_application_service_label(application)}. "
			"Our team will review them shortly."
		),
		cta_label="Track application",
		cta_path="/dashboard",
	)


def _fallback_operational_staff(roles: list[str] | None = None) -> StaffUser | None:
	from core.services.task_assignment_service import staff_can_own_cases

	role_filters = roles or ["case_processor", "reviewer", "ops_manager"]
	candidates = (
		StaffUser.objects.filter(is_active=True, role__in=role_filters)
		.exclude(access_scope="easyfly_only")
		.exclude(role="admin")
		.order_by("id")
	)
	for staff in candidates:
		if staff_can_own_cases(staff):
			return staff
	return None


def _resolve_case_ops_owner(application: Application, include_fallback: bool = True) -> StaffUser | None:
	recent_task = (
		Task.objects.filter(application=application, assigned_staff__isnull=False)
		.exclude(assigned_staff__access_scope="easyfly_only")
		.select_related("assigned_staff")
		.order_by("-updated_at", "-id")
		.first()
	)
	if recent_task and recent_task.assigned_staff and recent_task.assigned_staff.is_active:
		from core.services.task_assignment_service import staff_can_own_cases

		if staff_can_own_cases(recent_task.assigned_staff):
			return recent_task.assigned_staff

	audit_logs = getattr(application, "audit_logs", None) or []
	for entry in reversed(audit_logs):
		if not isinstance(entry, dict):
			continue
		actor = str(entry.get("actor") or "").strip().lower()
		if not actor.startswith("staff:"):
			continue
		username = actor.split(":", 1)[1].strip()
		if not username:
			continue
		staff_user = StaffUser.objects.filter(
			is_active=True,
			username__iexact=username,
			role__in=["case_processor", "reviewer", "ops_manager"],
		).exclude(access_scope="easyfly_only").first()
		if staff_user:
			return staff_user

	if include_fallback:
		return task_assignment_service.get_least_loaded_staff(roles=["ops_manager"]) or _fallback_operational_staff(["ops_manager"])
	return None


def _create_task_with_required_fields(
	*,
	application: Application,
	assigned_staff: StaffUser | None,
	task_type: str,
	description: str,
	status: str,
	priority: str,
	deadline: datetime | None,
	sla_hours: int | None,
) -> Task | None:
	clean_description = (description or "").strip()
	if not assigned_staff or not deadline or not clean_description:
		return None

	return Task.objects.create(
		application=application,
		assigned_staff=assigned_staff,
		created_by=application.user,
		task_type=task_type,
		description=clean_description,
		status=status,
		priority=priority,
		deadline=deadline,
		sla_hours=sla_hours,
	)


def _create_auto_case_task(
	*,
	application: Application,
	unique_key: str,
	assignee: StaffUser | None,
	deadline: datetime,
	action_required: str,
	task_type: str,
	priority: str,
	sla_hours: int | None,
) -> Task | None:
	marker = f"[auto_task:{unique_key}]"
	if Task.objects.filter(application=application, description__icontains=marker).exists():
		return None

	resolved_assignee = assignee or _fallback_operational_staff()
	from core.services.task_assignment_service import staff_can_own_cases

	if not staff_can_own_cases(resolved_assignee):
		resolved_assignee = _fallback_operational_staff()
	if not staff_can_own_cases(resolved_assignee):
		return None

	deadline_label = timezone.localtime(deadline).strftime("%Y-%m-%d %H:%M")
	assigned_label = resolved_assignee.full_name or resolved_assignee.username
	description = (
		f"{marker} Case {application.reference_number}: {action_required} "
		f"Assigned person: {assigned_label}. Deadline: {deadline_label}."
	)

	return _create_task_with_required_fields(
		application=application,
		assigned_staff=resolved_assignee,
		task_type=task_type,
		description=description,
		status="new",
		priority=priority,
		deadline=deadline,
		sla_hours=sla_hours,
	)


def _cancel_open_correction_followup_tasks(application: Application, reason: str) -> int:
	now_ts = timezone.now()
	tasks_to_cancel = Task.objects.filter(
		application=application,
		status__in=PENDING_TASK_STATUSES,
	).filter(
		Q(description__icontains="[auto_task:correction-reminder:")
		| Q(description__icontains="[auto_task:correction-escalation:")
	)
	count = tasks_to_cancel.count()
	if not count:
		return 0

	for task in tasks_to_cancel:
		notes = (task.completion_notes or "").strip()
		task.completion_notes = f"{notes}\n{reason}".strip() if notes else reason
		task.status = "cancelled"
		task.completed_at = now_ts
		task.updated_at = now_ts
		task.save(update_fields=["completion_notes", "status", "completed_at", "updated_at"])

	return count


def _ensure_correction_reminder_tasks(application: Application) -> None:
	if (getattr(application, "current_stage", "") or "").strip().lower() != "correction_requested":
		return
	if not application.correction_requested_at:
		return

	ops_owner = _resolve_case_ops_owner(application)
	marker = _current_correction_marker(application)
	for reminder_hours in (24, 48):
		deadline = application.correction_requested_at + timedelta(hours=reminder_hours)
		_create_auto_case_task(
			application=application,
			unique_key=f"correction-reminder:{application.id}:{marker}:{reminder_hours}",
			assignee=ops_owner,
			deadline=deadline,
			action_required=(
				f"Correction follow-up task ({reminder_hours}h). Contact customer if corrected documents are not re-uploaded."
			),
			task_type="delivery_follow_up",
			priority="high",
			sla_hours=reminder_hours,
		)

	_ensure_correction_escalation_task(application, marker)


def _ensure_correction_escalation_task(application: Application, marker: str) -> None:
	if not application.correction_requested_at:
		return
	if application.last_reuploaded_at and application.last_reuploaded_at > application.correction_requested_at:
		return
	escalation_owner = task_assignment_service.get_least_loaded_staff(roles=["ops_manager"]) or _fallback_operational_staff(["ops_manager"])
	escalation_deadline = application.correction_requested_at + timedelta(hours=72)
	_create_auto_case_task(
		application=application,
		unique_key=f"correction-escalation:{application.id}:{marker}:72",
		assignee=escalation_owner,
		deadline=escalation_deadline,
		action_required=(
			"72-hour escalation task. No customer re-upload after correction request. Escalate and intervene immediately."
		),
		task_type="delivery_follow_up",
		priority="urgent",
		sla_hours=72,
	)


def _application_is_express(application: Application) -> bool:
	"""True for Express / Urgent fee plans — process as priority in the pipeline."""
	from core.evisa import plan_code_is_express

	return plan_code_is_express(getattr(application, "fee_plan_code", "") or "")


def _fee_plan_email_label(application: Application) -> str:
	"""Human label for emails — Express stays Express even when stored as an overlay code."""
	from core.evisa import plan_code_is_express, strip_express_overlay

	code = (getattr(application, "fee_plan_code", None) or "").strip()
	if not code:
		return ""
	if plan_code_is_express(code):
		return "Express"
	base = strip_express_overlay(code) or code
	cleaned = base.replace("_", " ").replace("-", " ").strip()
	if cleaned.lower() in {"standard", "default"}:
		return "Standard"
	return cleaned.title()


def _notify_express_case_paid(application: Application) -> None:
	"""Alert ops when an Express full payment is confirmed so the case is treated as urgent."""
	if not _application_is_express(application):
		return
	ref = str(getattr(application, "reference_number", "") or application.id)
	_append_audit_log(
		application,
		action="express_payment_confirmed",
		actor="system",
		metadata={"note": "Customer paid Express fee plan — process as urgent/priority."},
	)
	application.save(update_fields=["audit_logs", "updated_at"])
	_one_time_alert(
		key=f"express:paid:{application.id}:{timezone.localdate().isoformat()}",
		alert_type="system",
		severity="critical",
		title="Express case paid — urgent",
		message=f"{ref} paid the Express fee. Prioritise processing.",
		source_reference=ref,
		metadata={"application_id": application.id, "fee_plan_code": application.fee_plan_code, "notify_roles": ["ops_manager", "case_processor"]},
	)
	_send_ops_manager_alert_email(
		subject="FlyOCI - Express / Urgent Case Paid",
		message=f"{ref} has paid the Express fee plan and should be processed with priority.",
	)


def _application_has_uploaded_documents(application: Application) -> bool:
	return (
		Document.objects.filter(application=application)
		.exclude(file_path__isnull=True)
		.exclude(file_path="")
		.exists()
	)


def _complete_open_tasks_matching(
	application: Application,
	*,
	reason: str,
	task_types: list[str] | None = None,
	description_contains: str | None = None,
) -> int:
	qs = Task.objects.filter(application=application, status__in=["new", "in_progress", "blocked"])
	if task_types:
		qs = qs.filter(task_type__in=task_types)
	if description_contains:
		qs = qs.filter(description__icontains=description_contains)
	now_ts = timezone.now()
	count = 0
	for task in qs:
		notes = (task.completion_notes or "").strip()
		task.completion_notes = f"{notes}\n{reason}".strip() if notes else reason
		task.status = "completed"
		task.completed_at = now_ts
		task.updated_at = now_ts
		task.save(update_fields=["completion_notes", "status", "completed_at", "updated_at"])
		count += 1
	return count


def _ensure_payment_confirmed_processing_task(application: Application) -> None:
	is_paid = bool(getattr(application, "payment_confirmed", False)) or (
		(getattr(application, "full_payment_status", "") or "").strip().lower() == "paid"
	)
	if not is_paid:
		return

	_complete_open_tasks_matching(
		application,
		reason="Auto-completed: customer paid the service fee.",
		description_contains="[auto_task:assessment-await-payment:",
	)

	# Do not spawn Form Filling work on cases that already moved past that stage.
	current_stage = (getattr(application, "current_stage", "") or "").strip().lower()
	application_status = (getattr(application, "application_status", "") or "").strip().lower()
	kanban = (getattr(application, "kanban_stage", "") or "").strip().upper()
	if (
		current_stage in {"submitted", "decision_received", "closed"}
		or application_status in {"completed", "submitted", "dispatched", "rejected"}
		or kanban in {"READY_FOR_SUBMISSION", "SUBMITTED", "DELIVERED"}
	):
		return

	has_documents = _application_has_uploaded_documents(application)
	has_open_review = ApplicationListCreateAPIView._has_open_tasks(
		application, ("document_review", "audit")
	)

	# Keep continuity with existing case owner when present; otherwise routing / least-loaded.
	from core.services.task_routing_service import resolve_assignee_for_application

	assignee = (
		_resolve_case_ops_owner(application, include_fallback=False)
		or resolve_assignee_for_application(
			application,
			task_type="form_filling" if has_documents and not has_open_review else "other",
			roles=["case_processor", "reviewer", "ops_manager"],
		)
		or _fallback_operational_staff(["case_processor", "reviewer", "ops_manager"])
	)
	from core.services.task_assignment_service import staff_can_own_cases

	if not staff_can_own_cases(assignee):
		assignee = _fallback_operational_staff(["case_processor", "reviewer", "ops_manager"])
	if not staff_can_own_cases(assignee):
		return

	Task.objects.filter(
		application=application,
		assigned_staff__isnull=True,
		status__in=["new", "in_progress", "blocked"],
	).update(assigned_staff=assignee, updated_at=timezone.now())

	payment_marker = (
		application.payment_confirmed_at.isoformat()
		if getattr(application, "payment_confirmed_at", None)
		else str(getattr(application, "full_payment_id", "") or timezone.now().isoformat())
	)
	is_express = _application_is_express(application)
	sla_hours = 12 if is_express else 24
	processing_deadline = timezone.now() + timedelta(hours=sla_hours)

	# Paid but no docs yet → Document Upload Pending (not Form Filling).
	if not has_documents:
		if kanban not in {"DOCUMENT_UPLOAD_PENDING", "READY_FOR_SUBMISSION", "SUBMITTED", "DELIVERED"}:
			application.kanban_stage = "DOCUMENT_UPLOAD_PENDING"
			application.save(update_fields=["kanban_stage", "updated_at"])
		_complete_open_tasks_matching(
			application,
			reason="Auto-completed: form filling waits until customer uploads documents.",
			task_types=["form_filling"],
		)
		await_task = _create_auto_case_task(
			application=application,
			unique_key=f"payment-await-docs:{application.id}:{payment_marker}",
			assignee=assignee,
			deadline=processing_deadline,
			action_required=(
				"EXPRESS / URGENT: Customer paid. Wait for document upload, then send reminder if needed."
				if is_express
				else "Payment confirmed. Wait for customer document upload before form filling."
			),
			task_type="other",
			priority="urgent" if is_express else "high",
			sla_hours=sla_hours,
		)
		if await_task and await_task.status != "blocked":
			await_task.status = "blocked"
			await_task.save(update_fields=["status", "updated_at"])
		if is_express:
			_notify_express_case_paid(application)
		return

	# Docs present but document review still open.
	assessment_done = (getattr(application, "audit_result", "") or "").strip().lower() == "green" or bool(
		getattr(application, "audit_skipped", False)
	)
	if has_open_review and not assessment_done:
		_complete_open_tasks_matching(
			application,
			reason="Auto-completed: form filling waits until document review is finished.",
			task_types=["form_filling"],
		)
		if is_express:
			_notify_express_case_paid(application)
		return

	if has_open_review and assessment_done:
		from core.services.task_completion_service import (
			_staff_who_completed_assessment,
			complete_pending_tasks,
		)

		complete_pending_tasks(
			application,
			reason="Completed: assessment submitted.",
			task_types=["document_review", "audit"],
			actor=_staff_who_completed_assessment(application),
		)

	# Docs ready and review clear → Form Filling work.
	_complete_open_tasks_matching(
		application,
		reason="Auto-completed: customer documents received; moving to form filling.",
		description_contains="[auto_task:payment-await-docs:",
	)
	if kanban in {"", "DOCUMENT_UPLOAD_PENDING", "PAYMENT_PENDING", "NEW_LEAD", "ASSESSMENT_COMPLETED"}:
		application.kanban_stage = "FORM_FILLING"
		application.save(update_fields=["kanban_stage", "updated_at"])

	_create_auto_case_task(
		application=application,
		unique_key=f"payment-processing:{application.id}",
		assignee=assignee,
		deadline=processing_deadline,
		action_required=(
			"EXPRESS / URGENT: Customer paid Express fee. Documents ready — start form filling with priority."
			if is_express
			else "Payment is confirmed and documents are ready. Start form filling now."
		),
		task_type="form_filling",
		priority="urgent" if is_express else "high",
		sla_hours=sla_hours,
	)
	if is_express:
		_notify_express_case_paid(application)


def _run_document_quality_checks(uploaded_file) -> list[str]:
	def _extract_dimensions(raw_data: bytes) -> tuple[int, int] | None:
		if len(raw_data) < 24:
			return None
		# PNG: width/height are stored in IHDR at fixed offsets.
		if raw_data.startswith(b"\x89PNG\r\n\x1a\n"):
			width = int.from_bytes(raw_data[16:20], "big", signed=False)
			height = int.from_bytes(raw_data[20:24], "big", signed=False)
			if width > 0 and height > 0:
				return width, height
		# JPEG: scan markers until SOF block with image size.
		if raw_data[:2] == b"\xff\xd8":
			index = 2
			while index + 9 < len(raw_data):
				if raw_data[index] != 0xFF:
					index += 1
					continue
				marker = raw_data[index + 1]
				if marker in {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}:
					height = int.from_bytes(raw_data[index + 5:index + 7], "big", signed=False)
					width = int.from_bytes(raw_data[index + 7:index + 9], "big", signed=False)
					if width > 0 and height > 0:
						return width, height
				segment_len = int.from_bytes(raw_data[index + 2:index + 4], "big", signed=False)
				if segment_len < 2:
					break
				index += 2 + segment_len
		return None

	def _byte_entropy(sample: bytes) -> float:
		if not sample:
			return 0.0
		counts = Counter(sample)
		total = float(len(sample))
		entropy = 0.0
		for count in counts.values():
			probability = count / total
			entropy -= probability * math.log2(probability)
		return entropy

	issues: list[str] = []
	file_size = int(getattr(uploaded_file, "size", 0) or 0)
	if file_size and file_size < DOC_MIN_SIZE_BYTES:
		issues.append("too_small")

	try:
		uploaded_file.seek(0)
		raw_data = uploaded_file.read()
		uploaded_file.seek(0)
		dimensions = _extract_dimensions(raw_data)
		if dimensions:
			width, height = dimensions
			if width < DOC_MIN_DIMENSION_PX or height < DOC_MIN_DIMENSION_PX:
				issues.append("too_small")
			aspect_ratio = width / max(height, 1)
			if aspect_ratio > DOC_MAX_ASPECT_RATIO or aspect_ratio < DOC_MIN_ASPECT_RATIO:
				issues.append("cropped")

		entropy = _byte_entropy(raw_data[:8192])
		if entropy < 4.0:
			issues.append("blurry")
		if entropy < 3.0:
			issues.append("poor_quality")
	except Exception:
		issues.append("poor_quality")

	if len(set(issues)) >= 2 and "poor_quality" not in issues:
		issues.append("poor_quality")

	return sorted(set(issues))


def _create_document_quality_warning(application: Application, document: Document, issues: list[str]) -> None:
	if not issues:
		return

	key = f"quality:{application.reference_number}"
	message = (
		f"Document quality warning for {application.reference_number}: "
		f"{document.document_name or document.document_type} failed checks ({', '.join(issues)})."
	)
	alert, created = AdminAlert.objects.get_or_create(
		key=key,
		defaults={
			"alert_type": "system",
			"severity": "medium",
			"status": "open",
			"title": "Document quality warning",
			"message": message,
			"source_reference": application.reference_number,
			"metadata": {
				"application_id": application.id,
				"document_id": document.id,
				"issues": issues,
				"notify_roles": ["case_processor", "reviewer", "ops_manager"],
			},
			"occurrences": 1,
			"first_seen_at": timezone.now(),
			"last_seen_at": timezone.now(),
		},
	)
	if created:
		return

	previous_status = alert.status
	alert.alert_type = "system"
	alert.severity = "medium"
	alert.status = "open"
	alert.title = "Document quality warning"
	alert.message = message
	alert.source_reference = application.reference_number
	alert.metadata = {
		"application_id": application.id,
		"document_id": document.id,
		"issues": issues,
		"notify_roles": ["case_processor", "reviewer", "ops_manager"],
	}
	alert.last_seen_at = timezone.now()
	alert.occurrences = (alert.occurrences or 0) + 1
	if previous_status != "open":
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




def _is_oci_service(service) -> bool:
	service_type = (getattr(service, "service_type", None) or "").strip().lower()
	return "oci" in service_type


def _is_fresh_oci_service(service) -> bool:
	"""Fresh / New OCI — may fall back to the global Assessment product fee."""
	service_type = (getattr(service, "service_type", None) or "").strip().lower().replace("-", "_")
	return service_type in {"new_oci", "first_time_oci"}


def _audit_fee_pence(service: Service | None = None, country_slug: str | None = None) -> int:
	"""
	Early / initial assessment fee in pence.

	Rule: use the selected service's `audit_fee` when defined (>0).
	CountryServiceOffering.audit_fee overrides when set for the pricing country.
	If not defined (0), assessment is not offered → customer pays full service fee.
	For Fresh/New OCI only: if the service fee is 0, fall back to the active
	`document_audit` Assessment product (legacy global £15).
	"""
	from core.country_pricing import resolve_audit_fee_major

	# 1) Country override or per-service assessment fee.
	if service is not None:
		try:
			svc_amount, _source = resolve_audit_fee_major(service, country_slug)
			svc_pence = int((Decimal(svc_amount) * Decimal("100")).quantize(Decimal("1")))
		except Exception:
			svc_pence = 0
		if svc_pence > 0:
			return svc_pence

	# 2) Fresh OCI only: fall back to global Assessment product when service fee is unset.
	if service is None or _is_fresh_oci_service(service):
		row = (
			Service.objects.filter(service_type="document_audit", is_active=True)
			.order_by("id")
			.first()
		)
		if row is not None:
			amount = row.total_fee or row.base_fee or row.audit_fee or Decimal("0")
			try:
				pence = int((Decimal(amount) * Decimal("100")).quantize(Decimal("1")))
			except Exception:
				pence = 0
			if pence > 0:
				return pence

	return 0


def _application_pricing_country(application: Application) -> str:
	return (getattr(application, "pricing_country_slug", None) or "").strip()


def _audit_credit_validity_days() -> int:
	return max(int(getattr(settings, "AUDIT_CREDIT_VALIDITY_DAYS", 30)), 0)


def _parse_accuracy_window(request):
	from_raw = (request.query_params.get("from") or timezone.localdate().isoformat()).strip()
	to_raw = (request.query_params.get("to") or timezone.localdate().isoformat()).strip()
	try:
		from_date = datetime.fromisoformat(from_raw).date()
		to_date = datetime.fromisoformat(to_raw).date()
	except ValueError:
		return None, None, api_error(
			"Invalid date format. Use YYYY-MM-DD for from and to.",
			error_code="VALIDATION_ERROR",
			http_status=status.HTTP_400_BAD_REQUEST,
		)

	if from_date > to_date:
		from_date, to_date = to_date, from_date

	return from_date, to_date, None


def _build_document_access_url(request, document_id: int, has_file_path: bool) -> str:
	if not has_file_path:
		return ""
	return request.build_absolute_uri(f"/api/documents/{document_id}/file/")


def _resolve_document_full_path(file_path: str) -> Path:
	normalized = (file_path or "").replace("\\", "/").strip().lstrip("/")
	if not normalized:
		return Path("")

	# Absolute filesystem path already.
	absolute = Path(file_path)
	if absolute.is_absolute() and absolute.exists() and absolute.is_file():
		return absolute.resolve()

	if normalized.startswith("media/"):
		normalized = f"uploads/{normalized[len('media/') :]}"

	candidates: list[Path] = []
	# Stored as uploads/encrypted/... relative to BASE_DIR.
	candidates.append((settings.BASE_DIR / normalized).resolve())
	# Stored relative to MEDIA_ROOT (uploads/).
	if normalized.startswith("uploads/"):
		candidates.append((Path(settings.MEDIA_ROOT) / normalized[len("uploads/") :]).resolve())
	else:
		candidates.append((Path(settings.MEDIA_ROOT) / normalized).resolve())
	# Encrypted docs live under MEDIA_ROOT/encrypted/.
	if "encrypted/" in normalized:
		tail = normalized.split("encrypted/", 1)[-1]
		candidates.append((Path(settings.MEDIA_ROOT) / "encrypted" / tail).resolve())

	for candidate in candidates:
		if candidate.exists() and candidate.is_file():
			return candidate

	return candidates[0]


def _apply_audit_snapshot(application: Application) -> Application:
	from core.country_pricing import get_active_country_offering, resolve_service_fee_major
	from core.fee_category_api import resolve_fee_plan

	# Never rewrite amounts on already-paid cases.
	paid_locked = bool(application.payment_confirmed or application.full_payment_status == "paid")
	pricing_country = _application_pricing_country(application)
	previous_amount_due = int(application.amount_due_pence or 0)
	previous_plan = (application.fee_plan_code or "").strip()

	# Keep unpaid applications aligned with assessment fee (0 = not offered).
	# Prefer country override / selected service audit_fee; Fresh OCI may use document_audit fallback.
	if not application.audit_fee_paid:
		application.audit_fee_pence = _audit_fee_pence(application.service, pricing_country)

	# While unpaid, resolve service total from origin option → Express catalog → country override → fee plan.
	# Express can be a catalog plan OR an overlay (`<base>__express`) when the service has no Express fee.
	if not paid_locked and application.service_id:
		from core.evisa import (
			ORIGIN_OPTION_PLAN_PREFIX,
			parse_origin_option_id_from_plan_code,
			resolve_origin_visa_option,
			plan_code_is_express,
			strip_express_overlay,
			with_express_overlay,
		)

		wanted_express = plan_code_is_express(application.fee_plan_code)
		express_plan = (
			application.service.fee_plans.filter(plan_code__iexact="express", is_active=True).first()
			if wanted_express
			else None
		)
		has_catalog_express = express_plan is not None

		option_id = parse_origin_option_id_from_plan_code(application.fee_plan_code or "")
		option = resolve_origin_visa_option(option_id)
		if option is not None:
			locked_pence = to_minor_units(option.fee, _audit_currency())
			application.service_total_pence = locked_pence
			base_code = f"{ORIGIN_OPTION_PLAN_PREFIX}{option.id}"
			application.fee_plan_code = with_express_overlay(base_code) if wanted_express else base_code
			application.fee_plan_fee_pence = locked_pence
		elif wanted_express and express_plan is not None:
			# Catalog Express has its own fee — do not replace it with country/standard pricing.
			locked_pence = to_minor_units(express_plan.fee, _audit_currency())
			application.service_total_pence = locked_pence
			application.fee_plan_code = express_plan.plan_code
			application.fee_plan_fee_pence = locked_pence
		else:
			offering = get_active_country_offering(application.service, pricing_country)
			if offering is not None:
				locked_major, _source = resolve_service_fee_major(application.service, pricing_country)
				locked_pence = to_minor_units(locked_major, _audit_currency())
				application.service_total_pence = locked_pence
				base_code = strip_express_overlay(application.fee_plan_code or "") or "standard"
				if base_code.lower() == "express":
					base_code = "standard"
				application.fee_plan_code = with_express_overlay(base_code) if wanted_express else base_code
				application.fee_plan_fee_pence = locked_pence
			else:
				lookup_code = strip_express_overlay(application.fee_plan_code or "")
				if lookup_code.lower() == "express" and not has_catalog_express:
					lookup_code = "standard"
				plan = resolve_fee_plan(application.service, lookup_code or None)
				if plan is not None:
					locked_pence = to_minor_units(plan.fee, _audit_currency())
					application.service_total_pence = locked_pence
					if wanted_express and not has_catalog_express:
						application.fee_plan_code = with_express_overlay(plan.plan_code)
					elif wanted_express:
						application.fee_plan_code = express_plan.plan_code if express_plan else with_express_overlay(plan.plan_code)
					else:
						application.fee_plan_code = plan.plan_code
					application.fee_plan_fee_pence = locked_pence
				else:
					application.service_total_pence = to_minor_units(application.service.total_fee, _audit_currency())
					base_code = strip_express_overlay(application.fee_plan_code or "") or "standard"
					application.fee_plan_code = with_express_overlay(base_code) if wanted_express else base_code
					application.fee_plan_fee_pence = application.service_total_pence

	audit_credit_is_valid = False
	if application.audit_fee_paid:
		validity_days = _audit_credit_validity_days()
		if validity_days == 0:
			audit_credit_is_valid = True
		elif application.audit_fee_paid_at:
			audit_credit_is_valid = application.audit_fee_paid_at >= (timezone.now() - timedelta(days=validity_days))
	if application.audit_skipped:
		application.audit_credit_pence = 0
	elif audit_credit_is_valid:
		application.audit_credit_pence = min(application.audit_fee_pence, application.service_total_pence)
	else:
		application.audit_credit_pence = 0
	application.amount_due_pence = max(application.service_total_pence - application.audit_credit_pence, 0)
	update_fields = [
		"audit_fee_pence",
		"service_total_pence",
		"audit_credit_pence",
		"amount_due_pence",
		"fee_plan_code",
		"fee_plan_fee_pence",
		"updated_at",
	]
	# Drop a pending Stripe session if the amount or plan changed so checkout cannot reuse £88 for Express.
	if (
		not paid_locked
		and (application.full_payment_status or "") == "created"
		and (
			int(application.amount_due_pence or 0) != previous_amount_due
			or (application.fee_plan_code or "").strip() != previous_plan
		)
	):
		application.full_payment_order_id = ""
		application.full_payment_status = ""
		update_fields.extend(["full_payment_order_id", "full_payment_status"])
	application.save(update_fields=update_fields)
	return application


def _refresh_unpaid_pricing_snapshot(application: Application) -> Application:
	"""Recalculate service fee and amount due for unpaid applications ready to pay."""
	if application.payment_confirmed or (application.full_payment_status or "").strip().lower() == "paid":
		return application
	status = (application.application_status or "").strip().lower()
	stage = (application.current_stage or "").strip().lower()
	audit_result = (application.audit_result or "").strip().lower()
	skipped = bool(
		getattr(application, "audit_skipped", False)
		and getattr(application, "audit_skip_disclaimer_accepted", False)
	)
	if (
		audit_result == "green"
		or skipped
		or status == "payment_pending"
		or stage == "payment_pending"
	):
		return _apply_audit_snapshot(application)
	return application


def _decrypt_bytes_aes256(data: bytes) -> bytes:
	if len(data) < 13:
		raise ValueError("Encrypted payload is invalid.")

	key = _get_document_aes256_key()
	nonce = data[:12]
	ciphertext = data[12:]
	aesgcm = AESGCM(key)
	return aesgcm.decrypt(nonce, ciphertext, None)


def _serialize_document_for_response(request, document: Document) -> dict:
	payload = DocumentSerializer(document).data
	payload["file_path"] = _build_document_access_url(request, document.id, bool(payload.get("file_path", "")))
	return payload


def _audit_document_label(document_type: str) -> str:
	return dict(Document.DOCUMENT_TYPES).get(document_type, document_type.replace("_", " ").title())


def _looks_like_uploaded_filename(value: str) -> bool:
	candidate = (value or "").strip()
	if not candidate:
		return False
	return bool(re.search(r"\.(pdf|jpe?g|png|gif|webp|heic|docx?|tiff?)$", candidate, re.I))


def _resolved_audit_document_name(document, document_type: str) -> str:
	if document and document.document_name:
		name = document.document_name.strip()
		if name and not _looks_like_uploaded_filename(name):
			return name
	return _audit_document_label(document_type)


def _resolve_audit_upload_document_type(application: Application, requested_type: str, checklist_item_id: str) -> str:
	valid_types = set(dict(Document.DOCUMENT_TYPES).keys())
	normalized_requested_type = (requested_type or "").strip().lower()
	if normalized_requested_type in valid_types:
		return normalized_requested_type

	normalized_checklist_item_id = (checklist_item_id or "").strip().lower()
	if normalized_checklist_item_id:
		if normalized_checklist_item_id.startswith("required-"):
			candidate_type = normalized_checklist_item_id[len("required-") :].strip()
			if candidate_type in valid_types:
				return candidate_type

		if normalized_checklist_item_id in valid_types:
			return normalized_checklist_item_id

	if str(checklist_item_id or "").strip().isdigit():
		existing_document = application.documents.filter(id=int(str(checklist_item_id).strip())).only("document_type").first()
		if existing_document and existing_document.document_type in valid_types:
			return existing_document.document_type

	return "other"


def _required_audit_document_types(application: Application) -> list[str]:
	required_document_types = ["passport", "proof_of_address", "photograph"]
	service_type = getattr(application.service, "service_type", "")

	if service_type in {"new_oci", "oci_renewal", "oci_update", "apostille", "document_audit"}:
		required_document_types.append("old_oci")

	if application.case_type == "passport" or service_type == "passport_renewal":
		required_document_types.append("signature")

	return list(dict.fromkeys(required_document_types))


def _build_audit_checklist(application: Application, audit_report: AuditReport) -> list[dict]:
	documents = list(application.documents.all().order_by("-created_at"))
	documents_by_type = {}
	for document in documents:
		documents_by_type.setdefault(document.document_type, document)

	findings = list(audit_report.findings.select_related("document").all().order_by("-created_at"))
	findings_by_document_id = {}
	standalone_findings = []
	for finding in findings:
		if finding.document_id:
			findings_by_document_id.setdefault(finding.document_id, finding)
		else:
			standalone_findings.append(finding)

	checklist_items = []
	for document_type in _required_audit_document_types(application):
		document = documents_by_type.get(document_type)
		finding = findings_by_document_id.get(document.id) if document else None
		checklist_items.append(
			{
				"id": document.id if document else f"required-{document_type}",
				"document_type": document_type,
				"document_name": _resolved_audit_document_name(document, document_type),
				"description": f"{_resolved_audit_document_name(document, document_type)} for review.",
				"common_mistakes": AUDIT_COMMON_MISTAKES.get(document_type, AUDIT_COMMON_MISTAKES["other"]),
				"required": True,
				"status": document.verification_status if document else "not_uploaded",
				"uploaded_file_name": document.original_filename if document and document.original_filename else "",
				"file_path": document.file_path if document and document.file_path else "",
				"finding_type": finding.finding_type if finding else "",
				"priority": finding.priority if finding else "",
				"verification_status": document.verification_status if document else "not_uploaded",
			}
		)

	for document in documents:
		if document.document_type in _required_audit_document_types(application):
			continue
		finding = findings_by_document_id.get(document.id)
		checklist_items.append(
			{
				"id": document.id,
				"document_type": document.document_type,
				"document_name": _resolved_audit_document_name(document, document.document_type),
				"description": _resolved_audit_document_name(document, document.document_type),
				"common_mistakes": AUDIT_COMMON_MISTAKES.get(document.document_type, AUDIT_COMMON_MISTAKES["other"]),
				"required": False,
				"status": document.verification_status,
				"uploaded_file_name": document.original_filename if document.original_filename else document.stored_filename,
				"file_path": document.file_path,
				"finding_type": finding.finding_type if finding else "",
				"priority": finding.priority if finding else "",
				"verification_status": document.verification_status,
			}
		)

	for finding in standalone_findings:
		checklist_items.append(
			{
				"id": finding.id,
				"document_type": finding.document.document_type if finding.document else "other",
				"document_name": finding.document.document_name if finding.document and finding.document.document_name else (finding.document.document_type if finding.document else "Auditor note"),
				"description": finding.finding_description,
				"common_mistakes": finding.required_action or finding.finding_description,
				"required": True,
				"status": "needs_correction" if not finding.resolved else "resolved",
				"uploaded_file_name": finding.document.original_filename if finding.document and finding.document.original_filename else "",
				"file_path": finding.document.file_path if finding.document else "",
				"finding_type": finding.finding_type,
				"priority": finding.priority,
				"verification_status": finding.document.verification_status if finding.document else "",
			}
		)

	return DocumentChecklistItemSerializer(checklist_items, many=True).data


def _get_audit_report(application: Application) -> AuditReport:
	report = AuditReport.objects.filter(application=application).order_by("-created_at").first()
	if report:
		return report

	return AuditReport.objects.create(
		application=application,
		audit_status="pending",
		overall_status="incomplete",
		audit_fee=to_major_units(application.audit_fee_pence or _audit_fee_pence(application.service), _audit_currency()),
	)


def _save_audit_document(application: Application, uploaded_file, document_type: str, document_name: str = "") -> Document:
	file_name = Path(uploaded_file.name).name
	resolved_document_name = (document_name or "").strip() or _audit_document_label(document_type)
	storage_path, safe_file_name, original_size = _store_encrypted_audit_document(
		uploaded_file,
		application.reference_number,
		document_type,
	)

	return Document.objects.create(
		application=application,
		document_type=document_type,
		document_name=resolved_document_name,
		original_filename=file_name,
		stored_filename=safe_file_name,
		file_path=storage_path,
		is_encrypted=True,
		encryption_algorithm="AES-256-GCM",
		file_size=original_size,
		mime_type=getattr(uploaded_file, "content_type", "") or "",
		verification_status="pending",
		verification_notes="",
		issue_reason="",
		required_action="",
		issue_priority="medium",
		issue_last_updated=timezone.now(),
	)


def _get_document_aes256_key() -> bytes:
	configured = (getattr(settings, "DOCUMENT_AES256_KEY", "") or "").strip()
	if configured:
		try:
			raw = base64.urlsafe_b64decode(configured)
			if len(raw) == 32:
				return raw
		except Exception:
			pass

	return hashlib.sha256(settings.SECRET_KEY.encode("utf-8")).digest()


def _encrypt_bytes_aes256(data: bytes) -> bytes:
	key = _get_document_aes256_key()
	nonce = secrets.token_bytes(12)
	aesgcm = AESGCM(key)
	encrypted = aesgcm.encrypt(nonce, data, None)
	return nonce + encrypted


def _store_encrypted_audit_document(uploaded_file, reference_number: str, label: str) -> tuple[str, str, int | None]:
	base_dir = Path(settings.MEDIA_ROOT) / "encrypted" / reference_number
	base_dir.mkdir(parents=True, exist_ok=True)

	file_name = Path(uploaded_file.name).name
	safe_name = file_name.replace(" ", "_")
	out_name = f"{label}_{timezone.now().strftime('%Y%m%d%H%M%S')}_{uuid4().hex}_{safe_name}.enc"
	full_path = base_dir / out_name

	original_bytes = uploaded_file.read()
	encrypted_bytes = _encrypt_bytes_aes256(original_bytes)
	with full_path.open("wb") as file_handle:
		file_handle.write(encrypted_bytes)

	rel_path = full_path.relative_to(settings.BASE_DIR)
	return str(rel_path).replace("\\", "/"), out_name, len(original_bytes)


def _signup_otp_cache_key(email: str) -> str:
	return f"signup_otp:{email}"


def _forgot_password_otp_cache_key(email: str) -> str:
	return f"forgot_password_otp:{email}"


def _change_password_otp_cache_key(email: str) -> str:
	return f"change_password_otp:{email}"


def _login_otp_cache_key(email: str) -> str:
	return f"login_otp:{(email or '').strip().lower()}"


def _login_otp_captcha_ok_key(email: str) -> str:
	return f"login_otp_captcha_ok:{(email or '').strip().lower()}"


def _login_otp_draft_cache_key(email: str) -> str:
	return f"login_otp_draft:{email}"


def _applicant_email_otp_cache_key(payer_id: int, email: str) -> str:
	return f"applicant_email_otp:{payer_id}:{email.strip().lower()}"


def _applicant_email_verified_cache_key(token: str) -> str:
	return f"applicant_email_verified:{token}"


APPLICANT_EMAIL_VERIFIED_TTL_SECONDS = 30 * 60


def _generate_numeric_otp() -> str:
	return f"{random.randint(100000, 999999)}"


def _generate_secure_password() -> str:
	return f"{secrets.token_urlsafe(24)}Aa1!"


def _render_email_html(title: str, body_html: str, cta_label: str = "", cta_url: str = "") -> str:
	"""Customer/staff HTML emails — always use the branded shell with FlyOCI logo."""
	from core.email_branding import render_email_html

	return render_email_html(title, body_html, cta_label=cta_label, cta_url=cta_url)


def _application_customer_name(application: Application) -> str:
	from core.utils.customer_name import resolve_application_customer_name

	name = resolve_application_customer_name(application)
	return name or "there"


def _application_service_label(application: Application) -> str:
	service = getattr(application, "service", None)
	if service is not None:
		name = (getattr(service, "service_name", None) or "").strip()
		if name:
			return name
		service_type = (getattr(service, "service_type", None) or "").strip()
		if service_type:
			choices = dict(getattr(Service, "SERVICE_TYPE_CHOICES", []) or [])
			return choices.get(service_type, service_type.replace("_", " ").title())
	fallback_type = (getattr(application, "service_type", None) or "").strip()
	if fallback_type:
		choices = dict(getattr(Service, "SERVICE_TYPE_CHOICES", []) or [])
		return choices.get(fallback_type, fallback_type.replace("_", " ").title())
	return "your service"


def _application_service_type_label(application: Application) -> str:
	service = getattr(application, "service", None)
	service_type = (
		(getattr(service, "service_type", None) if service is not None else None)
		or getattr(application, "service_type", None)
		or ""
	).strip()
	if not service_type:
		return ""
	choices = dict(getattr(Service, "SERVICE_TYPE_CHOICES", []) or [])
	return choices.get(service_type, service_type.replace("_", " ").title())


def _application_status_label(application: Application) -> str:
	status_key = (getattr(application, "application_status", None) or "").strip().lower()
	stage_key = (getattr(application, "current_stage", None) or "").strip().lower()
	labels = {
		"draft": "Draft / New lead",
		"registered": "Registered",
		"payment_pending": "Payment pending",
		"paid": "Payment confirmed",
		"audit_pending": "Assessment in progress",
		"under_review": "Under review",
		"correction_requested": "Documents required",
		"reuploaded_pending_review": "Re-upload under review",
		"submitted": "Submitted",
		"approved": "Approved",
		"completed": "Completed",
		"rejected": "Rejected",
		"in_preparation": "In preparation",
		"docs_received": "Documents received",
	}
	return labels.get(status_key) or labels.get(stage_key) or (status_key or stage_key or "In progress").replace("_", " ").title()


def _application_email_detail_rows(
	application: Application,
	*,
	extra_rows: list[tuple[str, str]] | None = None,
	include_amount_due: bool = True,
) -> list[tuple[str, str, bool]]:
	"""Shared application details for customer emails: service, refs, status, plan."""
	from core.email_branding import format_email_money

	reference = (application.reference_number or "").strip() or "—"
	file_number = (application.file_number or application.reference_number or "").strip() or "—"
	service_name = _application_service_label(application)
	service_type_label = _application_service_type_label(application)
	status_label = _application_status_label(application)
	fee_plan = _fee_plan_email_label(application)

	rows: list[tuple[str, str, bool]] = [
		("Service", service_name, True),
		("Reference", reference, True),
		("File number", file_number, False),
	]
	if service_type_label and service_type_label.lower() != service_name.lower():
		rows.append(("Service type", service_type_label, False))
	if fee_plan:
		rows.append(("Fee plan", fee_plan, False))
	rows.append(("Status", status_label, False))

	currency = _audit_currency()
	audit_fee_paid = bool(getattr(application, "audit_fee_paid", False))
	full_paid = bool(
		getattr(application, "payment_confirmed", False)
		or getattr(application, "full_payment_status", "") == "paid"
	)
	audit_fee_pence = int(getattr(application, "audit_fee_pence", 0) or 0)
	amount_due_pence = int(getattr(application, "amount_due_pence", 0) or 0)

	# After assessment payment, show that fee as Paid (not a bare unpaid "Amount due").
	if audit_fee_paid and audit_fee_pence > 0:
		rows.append(
			(
				"Assessment fee",
				f"{format_email_money(to_major_units(audit_fee_pence, currency), currency=currency)} · Paid",
				True,
			)
		)

	if include_amount_due and amount_due_pence > 0 and not full_paid:
		label = "Remaining balance" if audit_fee_paid else "Amount due"
		rows.append(
			(
				label,
				format_email_money(to_major_units(amount_due_pence, currency), currency=currency),
				True,
			)
		)

	for label, value in (extra_rows or []):
		if label and value:
			rows.append((str(label), str(value), False))
	return rows


def _application_details_plain(rows: list[tuple[str, str, bool]]) -> str:
	return "\n".join(f"{label}: {value}" for label, value, _emphasize in rows)


def _application_details_html(rows: list[tuple[str, str, bool]]) -> str:
	row_html = []
	for index, (label, value, emphasize) in enumerate(rows):
		border = "" if index == 0 else "border-top:1px solid #e8f0f8;"
		value_style = (
			"font-size:15px;font-weight:700;color:#041020;"
			if emphasize
			else "font-size:15px;font-weight:600;color:#041020;"
		)
		row_html.append(
			f"<tr>"
			f'<td style="padding:12px 16px;background:#f7fbff;font-size:13px;color:#627d98;width:42%;{border}">{escape(label)}</td>'
			f'<td style="padding:12px 16px;{value_style}{border}">{escape(str(value))}</td>'
			f"</tr>"
		)
	return (
		'<table cellpadding="0" cellspacing="0" style="width:100%;margin:20px 0;border:1px solid #dce7f8;border-radius:12px;overflow:hidden;">'
		f'{"".join(row_html)}'
		"</table>"
	)


def _send_application_email(application: Application, subject: str, message: str, html_message: str = "") -> bool:
	from core.services.email_delivery_log_service import send_tracked_email

	recipient = (getattr(application.user, "email", "") or "").strip()
	if not recipient and getattr(application, "created_by", None):
		recipient = (getattr(application.created_by, "email", "") or "").strip()
	if not recipient:
		pd = getattr(application, "personal_details", {})
		if isinstance(pd, dict):
			recipient = (pd.get("email") or pd.get("applicant_email") or pd.get("customer_email") or "").strip()
	if not recipient:
		logger.warning("No recipient email found for application %s", getattr(application, "reference_number", "unknown"))
		return False

	reference = getattr(application, "reference_number", "") or "—"
	try:
		delivered = send_tracked_email(
			subject=subject,
			message=message,
			recipient_list=[recipient],
			html_message=(html_message or None),
			fail_silently=False,
			recipient_type="user",
			context_label="application_notification",
			application_reference=reference,
			triggered_by="staff",
		)
		return delivered > 0
	except Exception as exc:
		logger.exception("Failed to send application email for %s: %s", getattr(application, "reference_number", "unknown"), exc)
		return False


def _send_step_confirmation_email(
	application: Application,
	*,
	step_title: str,
	step_body: str,
	cta_label: str = "",
	cta_path: str = "/dashboard",
	extra_rows: list[tuple[str, str]] | None = None,
	include_amount_due: bool = True,
) -> None:
	"""Customer confirmation after a completed application step — always includes service details."""
	from core.email_branding import get_frontend_base_url

	customer_name = _application_customer_name(application)
	service_name = _application_service_label(application)
	reference = (application.reference_number or "").strip() or "—"
	detail_rows = _application_email_detail_rows(
		application,
		extra_rows=extra_rows,
		include_amount_due=include_amount_due,
	)
	frontend_base = get_frontend_base_url()
	cta_url = f"{frontend_base}{cta_path}" if cta_path.startswith("/") else cta_path
	plain = (
		f"Hi {customer_name},\n\n"
		f"{step_body}\n\n"
		f"{_application_details_plain(detail_rows)}\n\n"
		f"Continue: {cta_url}\n\n"
		"FlyOCI"
	)
	_send_application_email(
		application,
		subject=f"FlyOCI - {step_title} · {service_name} · {reference}",
		message=plain,
		html_message=_render_email_html(
			title=step_title,
			body_html=(
				f"<p>Hi {escape(customer_name)},</p>"
				f"<p>{escape(step_body)}</p>"
				f"{_application_details_html(detail_rows)}"
			),
			cta_label=cta_label or "Open dashboard",
			cta_url=cta_url,
		),
	)


def _send_application_created_email(application: Application) -> None:
	service_name = _application_service_label(application)
	_send_step_confirmation_email(
		application,
		step_title="Application Created",
		step_body=(
			f"Your {service_name} application has been created successfully. "
			"You can continue from the link below to complete payment and upload documents."
		),
		cta_label="Continue application",
		cta_path=_build_service_upload_url(application),
	)


def _notify_staff_docs_reuploaded(application: Application) -> None:
	staff_email = (
		StaffUser.objects.filter(is_active=True, role__in=["case_processor", "reviewer", "ops_manager", "admin"])
		.exclude(email__isnull=True)
		.exclude(email="")
		.values_list("email", flat=True)
		.first()
	)
	recipient_list = []
	if staff_email:
		recipient_list.append(staff_email)
	elif getattr(settings, "DEFAULT_OPS_EMAIL", ""):
		recipient_list.append(getattr(settings, "DEFAULT_OPS_EMAIL"))

	if not recipient_list:
		return

	customer_name = f"{getattr(application.user, 'first_name', '')} {getattr(application.user, 'last_name', '')}".strip() or (getattr(application.user, "email", "") or "Customer")
	from core.email_branding import get_frontend_base_url

	frontend_base = get_frontend_base_url()

	try:
		send_mail(
			subject="FlyOCI - Customer Re-uploaded Documents",
			message=(
				f"Reference number: {application.reference_number}\n"
				f"Customer: {customer_name}\n"
				"Documents have been re-uploaded and are ready for second review.\n"
				f"Admin panel: {frontend_base}/admin/kanban"
			),
			from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
			recipient_list=recipient_list,
			html_message=_render_email_html(
				title="Customer Re-uploaded Documents",
				body_html=(
					f"<p>Reference number: <strong>{application.reference_number}</strong></p>"
					f"<p>Customer: <strong>{customer_name}</strong></p>"
					"<p>Documents have been re-uploaded and are ready for second review.</p>"
				),
				cta_label="Open Admin Panel",
				cta_url=f"{frontend_base}/admin/kanban",
			),
			fail_silently=not settings.DEBUG,
		)
	except Exception as exc:
		logger.warning("Failed to notify staff for re-upload %s: %s", application.reference_number, exc)


def _send_payment_reminder_email(application: Application, custom_message: str = "") -> bool:
	from core.email_branding import format_email_datetime, format_email_money, get_frontend_base_url

	application = _apply_audit_snapshot(application)
	frontend_base = get_frontend_base_url()
	currency = _audit_currency()
	amount_due_major = to_major_units(application.amount_due_pence or 0, currency)
	amount_label = format_email_money(amount_due_major, currency=currency)
	file_number = (application.file_number or application.reference_number or "").strip() or "—"
	reference = (application.reference_number or "").strip() or "—"
	service_name = getattr(getattr(application, "service", None), "service_name", None) or "your service"
	customer_name = (
		f"{getattr(application.user, 'first_name', '')} {getattr(application.user, 'last_name', '')}".strip()
		or (getattr(application.user, "email", "") or "there")
	)
	sent_at = format_email_datetime()
	pay_url = _payment_upload_link(application)

	msg_custom = (custom_message or "").strip()
	plain = (
		f"Hi {customer_name},\n\n"
		f"{(msg_custom + '\n\n') if msg_custom else ''}"
		f"This is a reminder to complete payment for {service_name}.\n\n"
		f"File number: {file_number}\n"
		f"Reference: {reference}\n"
		f"Amount due: {amount_label}\n"
		f"Reminder sent: {sent_at}\n\n"
		f"Pay now: {pay_url}\n\n"
		"FlyOCI"
	)
	custom_box_html = f'<div style="background:#f7fbff;border:1px solid #dce7f8;border-radius:8px;padding:12px 16px;margin:16px 0;font-size:14px;color:#102a43;white-space:pre-wrap;">{escape(msg_custom)}</div>' if msg_custom else ''
	body_html = f"""
		<p>Hi {escape(customer_name)},</p>
		{custom_box_html}
		<p>This is a reminder to complete payment for <strong>{escape(service_name)}</strong>.</p>
		<table cellpadding="0" cellspacing="0" style="width:100%;margin:20px 0;border:1px solid #dce7f8;border-radius:12px;overflow:hidden;">
		  <tr><td style="padding:12px 16px;background:#f7fbff;font-size:13px;color:#627d98;width:42%;">File number</td><td style="padding:12px 16px;font-size:15px;font-weight:700;color:#041020;">{escape(file_number)}</td></tr>
		  <tr><td style="padding:12px 16px;background:#f7fbff;font-size:13px;color:#627d98;border-top:1px solid #e8f0f8;">Reference</td><td style="padding:12px 16px;font-size:15px;font-weight:600;color:#041020;border-top:1px solid #e8f0f8;">{escape(reference)}</td></tr>
		  <tr><td style="padding:12px 16px;background:#f7fbff;font-size:13px;color:#627d98;border-top:1px solid #e8f0f8;">Amount due</td><td style="padding:12px 16px;font-size:18px;font-weight:800;color:#1c69dd;border-top:1px solid #e8f0f8;">{escape(amount_label)}</td></tr>
		  <tr><td style="padding:12px 16px;background:#f7fbff;font-size:13px;color:#627d98;border-top:1px solid #e8f0f8;">Reminder sent</td><td style="padding:12px 16px;font-size:14px;color:#334e68;border-top:1px solid #e8f0f8;">{escape(sent_at)}</td></tr>
		</table>
		<p style="margin:0;font-size:13px;color:#627d98;">Please complete payment to continue processing your application.</p>
	"""
	return _send_application_email(
		application,
		subject=f"FlyOCI — Payment reminder · {file_number} · {amount_label}",
		message=plain,
		html_message=_render_email_html(
			title="Complete Your Payment",
			body_html=body_html,
			cta_label="Pay Now",
			cta_url=pay_url,
		),
	)


def _send_upload_reminder_email(application: Application) -> None:
	from core.email_branding import format_email_datetime, get_frontend_base_url

	frontend_base = get_frontend_base_url()
	file_number = (application.file_number or application.reference_number or "").strip() or "—"
	reference = (application.reference_number or "").strip() or "—"
	sent_at = format_email_datetime()
	upload_url = f"{frontend_base}{_build_service_upload_url(application)}"
	service_name = _application_service_label(application)
	plain = (
		f"Payment confirmed for {service_name}. Please upload your required documents to continue.\n\n"
		f"File number: {file_number}\n"
		f"Reference: {reference}\n"
		f"Reminder sent: {sent_at}\n\n"
		f"Upload now: {upload_url}\n"
	)
	_send_application_email(
		application,
		subject=f"FlyOCI — Upload your documents · {file_number}",
		message=plain,
		html_message=_render_email_html(
			title="Upload Your Documents",
			body_html=(
				f"<p>Payment confirmed for <strong>{escape(service_name)}</strong>. Please upload your required documents to continue.</p>"
				f'<table cellpadding="0" cellspacing="0" style="width:100%;margin:20px 0;border:1px solid #dce7f8;border-radius:12px;overflow:hidden;">'
				f'<tr><td style="padding:12px 16px;background:#f7fbff;font-size:13px;color:#627d98;width:42%;">File number</td><td style="padding:12px 16px;font-weight:700;color:#041020;">{escape(file_number)}</td></tr>'
				f'<tr><td style="padding:12px 16px;background:#f7fbff;font-size:13px;color:#627d98;border-top:1px solid #e8f0f8;">Reference</td><td style="padding:12px 16px;font-weight:600;color:#041020;border-top:1px solid #e8f0f8;">{escape(reference)}</td></tr>'
				f'<tr><td style="padding:12px 16px;background:#f7fbff;font-size:13px;color:#627d98;border-top:1px solid #e8f0f8;">Reminder sent</td><td style="padding:12px 16px;color:#334e68;border-top:1px solid #e8f0f8;">{escape(sent_at)}</td></tr>'
				f"</table>"
			),
			cta_label="Upload Documents",
			cta_url=upload_url,
		),
	)


def _is_passport_renewal_application(application: Application) -> bool:
	service_type = (getattr(getattr(application, "service", None), "service_type", "") or "").strip().lower()
	return service_type == "passport_renewal"


def _mask_email(value: str) -> str:
	email = (value or "").strip()
	if "@" not in email:
		return ""
	local, domain = email.split("@", 1)
	if len(local) <= 2:
		local_masked = "*" * len(local)
	else:
		local_masked = f"{local[:2]}{'*' * (len(local) - 2)}"
	return f"{local_masked}@{domain}"


def _resolve_passport_case(case_reference: str) -> Application | None:
	ref = (case_reference or "").strip()
	if not ref:
		return None
	queryset = Application.objects.select_related("service", "user")
	return queryset.filter(
		Q(reference_number__iexact=ref) | Q(file_number__iexact=ref)
	).first()


def _notify_passport_quote_paid_ops(application: Application) -> None:
	recipient_list = []
	ops_email = getattr(settings, "DEFAULT_OPS_EMAIL", "").strip()
	if ops_email:
		recipient_list.append(ops_email)

	staff_email = (
		StaffUser.objects.filter(is_active=True, role__in=["case_processor", "reviewer", "ops_manager", "admin"])
		.exclude(email__isnull=True)
		.exclude(email="")
		.values_list("email", flat=True)
		.first()
	)
	if staff_email and staff_email not in recipient_list:
		recipient_list.append(staff_email)

	if not recipient_list:
		return

	customer_name = f"{getattr(application.user, 'first_name', '')} {getattr(application.user, 'last_name', '')}".strip() or (getattr(application.user, "email", "") or "Customer")
	try:
		send_mail(
			subject="FlyOCI - Passport Renewal Quote Paid",
			message=(
				f"Reference number: {application.reference_number}\n"
				f"Customer: {customer_name}\n"
				f"Paid amount: GBP {Decimal(application.quoted_fee or 0):.2f}\n"
				"Status updated to PAID."
			),
			from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
			recipient_list=recipient_list,
				html_message=_render_email_html(
					title="Passport Renewal Quote Paid",
					body_html=(
						f"<p>Reference number: <strong>{application.reference_number}</strong></p>"
						f"<p>Customer: <strong>{customer_name}</strong></p>"
						f"<p>Paid amount: <strong>GBP {Decimal(application.quoted_fee or 0):.2f}</strong></p>"
						"<p>Status updated to PAID.</p>"
					),
				),
			fail_silently=not settings.DEBUG,
		)
	except Exception as exc:
		logger.warning("Failed to send passport paid ops notification for %s: %s", application.reference_number, exc)


def _latest_audit_findings_payload(app: Application) -> list[dict]:
	latest_audit = app.audit_reports.order_by("-created_at").first()
	if not latest_audit:
		return []

	findings = latest_audit.findings.select_related("document").all().order_by("-created_at")
	payload = []
	for finding in findings:
		doc_label = ""
		if finding.document:
			doc_label = finding.document.document_name or finding.document.get_document_type_display() or finding.document.document_type
		payload.append(
			{
				"id": finding.id,
				"document_type": finding.document.document_type if finding.document else "other",
				"document_name": doc_label,
				"finding_description": finding.finding_description,
				"required_action": finding.required_action,
				"priority": finding.priority,
			}
		)
	return payload


QUESTIONNAIRE_ANSWERS_LOG_ACTION = "questionnaire_answers_saved"


def _normalize_questionnaire_answers(raw) -> dict[str, str]:
	if not isinstance(raw, dict):
		return {}
	out: dict[str, str] = {}
	for key, value in raw.items():
		code = str(key or "").strip()
		if not code:
			continue
		out[code] = "" if value is None else str(value)
	return out


def _load_questionnaire_answers(app: Application) -> dict[str, str]:
	loader = getattr(app, "load_questionnaire_answers", None)
	if callable(loader):
		return loader()
	return {}


def _save_questionnaire_answers(app: Application, answers) -> dict[str, str]:
	cleaned = _normalize_questionnaire_answers(answers)
	if not cleaned:
		return {}
	logs = app.audit_logs if isinstance(getattr(app, "audit_logs", []), list) else []
	updated = False
	for entry in reversed(logs):
		if not isinstance(entry, dict):
			continue
		if str(entry.get("action") or "").strip() != QUESTIONNAIRE_ANSWERS_LOG_ACTION:
			continue
		entry["metadata"] = {"answers": cleaned}
		entry["timestamp"] = timezone.now().isoformat()
		entry["actor"] = "customer"
		updated = True
		break
	if not updated:
		_append_audit_log(
			app,
			action=QUESTIONNAIRE_ANSWERS_LOG_ACTION,
			actor="customer",
			metadata={"answers": cleaned},
		)
	else:
		app.audit_logs = logs
	app.save(update_fields=["audit_logs", "updated_at"])
	return cleaned


def _append_audit_log(app: Application, action: str, actor: str, metadata: dict | None = None) -> None:
	current_logs = app.audit_logs if isinstance(getattr(app, "audit_logs", []), list) else []
	current_logs.append(
		{
			"action": action,
			"timestamp": timezone.now().isoformat(),
			"actor": actor,
			"metadata": metadata or {},
		}
	)
	app.audit_logs = current_logs


def _record_customer_application_message(
	app: Application,
	*,
	actor: str,
	message_body: str,
	subject: str = "",
	merge_into_notes: bool = True,
) -> str | None:
	"""Persist a customer note into the shared Messages thread (and optionally application.notes)."""
	body = str(message_body or "").strip()
	if not body:
		return None

	# Avoid duplicate consecutive identical customer notes (e.g. double-submit / draft restore).
	existing_logs = app.audit_logs if isinstance(getattr(app, "audit_logs", []), list) else []
	for log in reversed(existing_logs):
		if not isinstance(log, dict):
			continue
		if str(log.get("action") or "").strip().lower() != "application_message":
			continue
		metadata = log.get("metadata") if isinstance(log.get("metadata"), dict) else {}
		if str(metadata.get("sender") or "").strip().lower() != "customer":
			continue
		existing_body = str(metadata.get("message_body") or metadata.get("description") or "").strip()
		if existing_body == body:
			return str(metadata.get("message_id") or "") or None
		break

	message_id = str(uuid4())
	_append_audit_log(
		app,
		action="application_message",
		actor=actor,
		metadata={
			"message_id": message_id,
			"thread_id": f"application-{app.id}",
			"sender": "customer",
			"message_body": body,
			"subject": str(subject or "").strip() or "Customer message",
			"is_read": False,
			"read_by_staff_ids": [],
		},
	)
	if merge_into_notes:
		from core.utils.customer_name import merge_notes_preserving_applicant

		app.notes = merge_notes_preserving_applicant(app.notes, body)
	return message_id


def _normalize_flagged_documents(app: Application) -> list[dict]:
	payload: list[dict] = []
	for item in (app.flagged_documents or []):
		if not isinstance(item, dict):
			continue
		payload.append(
			{
				"document_type": str(item.get("doc_id") or item.get("document_type") or "").strip(),
				"document_name": str(item.get("doc_name") or item.get("document_name") or "").strip(),
				"issue_reason": str(item.get("issue") or item.get("issue_reason") or "").strip(),
				"required_action": str(item.get("required_action") or "").strip(),
				"status": "needs_fix",
			}
		)

	if payload:
		return payload

	for finding in _latest_audit_findings_payload(app):
		payload.append(
			{
				"document_type": str(finding.get("document_type") or "").strip(),
				"document_name": str(finding.get("document_name") or "").strip(),
				"issue_reason": str(finding.get("finding_description") or "").strip(),
				"required_action": str(finding.get("required_action") or "").strip(),
				"status": "needs_fix",
			}
		)

	if payload:
		return payload

	for document in app.documents.filter(verification_status__in=["needs_correction", "rejected"]).order_by("-updated_at"):
		payload.append(
			{
				"document_type": document.document_type,
				"document_name": document.document_name or document.get_document_type_display(),
				"issue_reason": getattr(document, "issue_reason", "") or document.verification_notes or "Document requires correction.",
				"required_action": getattr(document, "required_action", "") or "Please upload a corrected version.",
				"status": "needs_fix",
			}
		)
	return payload


def _correction_requested_reference_time(app: Application):
	if app.correction_requested_at:
		return app.correction_requested_at
	latest_audit = app.audit_reports.order_by("-created_at").first()
	if latest_audit and latest_audit.audit_date and latest_audit.overall_status in {"needs_correction", "incomplete"}:
		return latest_audit.audit_date
	return app.updated_at


def _all_flagged_documents_reuploaded(app: Application) -> tuple[bool, list[dict], list[dict]]:
	flagged_documents = _normalize_flagged_documents(app)
	if not flagged_documents:
		return False, [], []

	reference_time = _correction_requested_reference_time(app)
	all_documents = list(app.documents.all().order_by("-upload_date", "-id"))
	latest_by_type: dict[str, Document] = {}
	latest_by_name: dict[str, Document] = {}

	for doc in all_documents:
		doc_type_key = (doc.document_type or "").strip().lower()
		doc_name_key = (doc.document_name or "").strip().lower()
		if doc_type_key and doc_type_key not in latest_by_type:
			latest_by_type[doc_type_key] = doc
		if doc_name_key and doc_name_key not in latest_by_name:
			latest_by_name[doc_name_key] = doc

	missing: list[dict] = []
	matched: list[dict] = []

	for flagged in flagged_documents:
		doc_type = (flagged.get("document_type") or "").strip().lower()
		doc_name = (flagged.get("document_name") or "").strip().lower()
		latest_doc = latest_by_type.get(doc_type) if doc_type else latest_by_name.get(doc_name)
		uploaded_after_correction = bool(
			latest_doc and latest_doc.upload_date and (reference_time is None or latest_doc.upload_date > reference_time)
		)

		item = {
			"document_type": flagged.get("document_type") or "",
			"document_name": flagged.get("document_name") or "",
			"issue_reason": flagged.get("issue_reason") or "",
			"required_action": flagged.get("required_action") or "",
			"status": "reuploaded" if uploaded_after_correction else "needs_fix",
			"reuploaded": uploaded_after_correction,
			"reuploaded_at": latest_doc.upload_date.isoformat() if uploaded_after_correction and latest_doc else None,
		}
		if uploaded_after_correction:
			matched.append(item)
		else:
			missing.append(item)

	return len(missing) == 0, matched, missing


def _build_uploaded_requested_overview(app: Application) -> dict:
	service_type = (
		getattr(getattr(app, "service", None), "service_type", "")
		or getattr(app, "service_type", "")
		or ""
	).strip().lower()
	if not (service_type.startswith("evisa") or "evisa" in service_type):
		return {"requested_documents": [], "uploaded_documents": []}

	requested_documents = _normalize_flagged_documents(app)
	requested_keys = {
		(str(item.get("document_type") or "").strip().lower(), str(item.get("document_name") or "").strip().lower())
		for item in requested_documents
	}

	reference_time = _correction_requested_reference_time(app)
	uploaded_documents = []
	for document in app.documents.all().order_by("-upload_date", "-id"):
		doc_type = (document.document_type or "").strip().lower()
		doc_name = (document.document_name or "").strip().lower()
		uploaded_after_request = bool(
			document.upload_date and (reference_time is None or document.upload_date > reference_time)
		)
		uploaded_documents.append(
			{
				"document_type": document.document_type,
				"document_name": document.document_name or document.get_document_type_display(),
				"verification_status": document.verification_status,
				"uploaded_at": document.upload_date.isoformat() if document.upload_date else None,
				"is_requested": (doc_type, doc_name) in requested_keys or any(key[0] == doc_type and doc_type for key in requested_keys),
				"is_reupload": uploaded_after_request,
			}
		)

	return {
		"requested_documents": requested_documents,
		"uploaded_documents": uploaded_documents,
	}


def _resolve_unified_status(app: Application) -> str:
	current_stage = (app.current_stage or "").strip().lower()
	application_status = (app.application_status or "").strip().lower()
	audit_result = (app.audit_result or "").strip().lower()
	service_type = (
		getattr(getattr(app, "service", None), "service_type", "")
		or getattr(app, "service_type", "")
		or ""
	).strip().lower()
	is_evisa_case = service_type.startswith("evisa") or "evisa" in service_type

	if is_evisa_case:
		has_documents = (
			Document.objects.filter(application=app)
			.exclude(file_path__isnull=True)
			.exclude(file_path="")
			.exists()
		)
		kanban = (getattr(app, "kanban_stage", "") or "").strip().upper()
		is_paid = bool(getattr(app, "payment_confirmed", False)) or (
			(getattr(app, "full_payment_status", "") or "").strip().lower() == "paid"
		) or application_status == "paid"

		if application_status == "reuploaded_pending_review":
			return "reuploaded_pending_review"

		if current_stage == "correction_requested" or application_status == "correction_requested":
			return "pending_docs"
		if application_status == "rejected" or audit_result == "red":
			return "rejected"
		if application_status == "approved" or current_stage in {"decision_received", "closed"}:
			return "approved"
		if current_stage in {"registered", ""}:
			return "pending_email"
		if current_stage in {"email_confirmed", "payment_pending"} or application_status == "payment_pending":
			return "pending_payment"
		if (not has_documents) and is_paid and current_stage != "submitted" and kanban not in {"SUBMITTED", "DELIVERED"}:
			return "pending_docs"
		if current_stage == "paid" and not has_documents:
			return "pending_docs"
		if current_stage in {"docs_received", "in_preparation", "submitted"} or (current_stage == "paid" and has_documents):
			return "under_review"
		if application_status in {"under_review", "submitted", "paid"}:
			return "under_review" if has_documents or current_stage == "submitted" else "pending_docs"
		return "under_review"

	if application_status == "rejected" or audit_result == "red":
		return "rejected"
	if app.full_payment_status == "paid" or app.payment_confirmed:
		return "paid"
	if current_stage == "payment_pending" or application_status == "payment_pending":
		return "payment_pending"
	if current_stage == "correction_requested":
		if app.last_reuploaded_at and (not app.correction_resubmitted_at or app.last_reuploaded_at > app.correction_resubmitted_at):
			return "reuploaded_pending_review"
		return "correction_requested"
	if current_stage in {"audit_pending", "docs_received"} or application_status == "audit_pending":
		return "audit_pending"
	if audit_result == "green" or application_status == "approved":
		return "approved"
	if application_status in {"draft", "submitted", "under_review"}:
		return application_status
	return "under_review"


def _application_status_from_stage(backend_stage: str) -> str:
	normalized_stage = (backend_stage or "").strip().lower()
	stage_to_status = {
		"registered": "draft",
		"email_confirmed": "payment_pending",
		"payment_pending": "payment_pending",
		"paid": "paid",
		"audit_pending": "audit_pending",
		"docs_received": "under_review",
		"in_preparation": "under_review",
		"submitted": "submitted",
		"decision_received": "approved",
		"closed": "completed",
		"correction_requested": "correction_requested",
	}
	return stage_to_status.get(normalized_stage, "under_review")


def _build_admin_message_feed(app: Application) -> tuple[list[dict], list[dict]]:
	audit_logs = app.audit_logs if isinstance(getattr(app, "audit_logs", []), list) else []
	admin_messages: list[dict] = []
	reupload_requests: list[dict] = []
	seen: set[tuple[str, str, str]] = set()

	def _push_message(*, created_at: str, subject: str, message: str, sender: str, message_id: str = "") -> None:
		text = (message or "").strip()
		if not text:
			return
		key = (sender, text, (created_at or "")[:19])
		if key in seen:
			return
		seen.add(key)
		admin_messages.append(
			{
				"created_at": created_at,
				"subject": subject,
				"message": text,
				"sender": sender,
				"message_id": message_id,
			}
		)

	for index, log in enumerate(audit_logs):
		if not isinstance(log, dict):
			continue
		action = str(log.get("action") or "").strip().lower()
		metadata = log.get("metadata") if isinstance(log.get("metadata"), dict) else {}
		created_at = str(log.get("timestamp") or "").strip()

		if action == "application_message":
			message_text = str(metadata.get("message_body") or metadata.get("description") or "").strip()
			sender_raw = str(metadata.get("sender") or "").strip().lower()
			sender = "customer" if sender_raw == "customer" else "team"
			_push_message(
				created_at=created_at,
				subject=str(
					metadata.get("subject")
					or ("Customer message" if sender == "customer" else "FlyOCI team message")
				).strip(),
				message=message_text,
				sender=sender,
				message_id=str(metadata.get("message_id") or f"log-{index}").strip(),
			)

		elif action == "admin_customer_message":
			message_text = str(metadata.get("description") or metadata.get("message") or "").strip()
			_push_message(
				created_at=created_at,
				subject=str(metadata.get("subject") or "FlyOCI update").strip() or "FlyOCI update",
				message=message_text,
				sender="team",
				message_id=str(metadata.get("message_id") or f"admin-{index}").strip(),
			)

		if action == "correction_requested_by_admin":
			note = str(metadata.get("notes") or "").strip()
			flagged_documents = metadata.get("flagged_documents") if isinstance(metadata.get("flagged_documents"), list) else []
			reupload_requests.append(
				{
					"created_at": created_at,
					"note": note,
					"flagged_documents": flagged_documents,
				}
			)

	admin_messages.sort(key=lambda item: item.get("created_at") or "")
	return admin_messages, reupload_requests


def _normalize_country_choice(value: str) -> str:
	normalized = (value or "").strip().lower()
	if normalized in {"uk", "united kingdom", "great britain", "britain"}:
		return "UK"
	if normalized in {"us", "usa", "united states", "america"}:
		return "US"
	return "OTHER"


def _tracking_access_denied(request, app, req_otp):
	if req_otp:
		if app.tracking_otp != req_otp:
			return api_error("Tracking OTP required.", error_code="OTP_REQUIRED", http_status=status.HTTP_401_UNAUTHORIZED)
		if not app.tracking_otp_expires or app.tracking_otp_expires < timezone.now():
			return api_error("Tracking OTP expired.", error_code="OTP_EXPIRED", http_status=status.HTTP_401_UNAUTHORIZED)
		return None

	if request.user and request.user.is_authenticated and app.user and app.user.email:
		if request.user.email == app.user.email:
			return None

	return api_error("Tracking OTP required.", error_code="OTP_REQUIRED", http_status=status.HTTP_401_UNAUTHORIZED)


def _build_tracking_timeline(app):
	docs_ts = (
		Document.objects.filter(application=app)
		.order_by("upload_date")
		.values_list("upload_date", flat=True)
		.first()
	)
	service_type = (getattr(getattr(app, "service", None), "service_type", "") or "").strip().lower()
	if service_type == "passport_renewal":
		quote_status = (getattr(app, "quote_status", "") or "").strip().upper()
		raw_steps = [
			{"key": "registered", "label": "Registered", "timestamp": app.application_date or app.created_at},
			{"key": "docs_received", "label": "Documents Received", "timestamp": docs_ts},
			{"key": "quote_preparation", "label": "Quote Preparation", "timestamp": docs_ts or app.updated_at},
			{"key": "quote_ready", "label": "Quote Ready", "timestamp": getattr(app, "quote_set_at", None)},
			{"key": "payment_confirmed", "label": "Payment Confirmed", "timestamp": app.payment_confirmed_at},
			{"key": "in_preparation", "label": "In Preparation", "timestamp": app.updated_at if app.current_stage in {"in_preparation", "submitted", "decision_received", "closed"} else None},
			{"key": "submitted", "label": "Submitted", "timestamp": app.submission_date},
			{"key": "completed", "label": "Completed", "timestamp": app.completion_date},
		]

		active_key = "registered"
		if docs_ts:
			active_key = "quote_preparation"
		if quote_status in {"QUOTED", "QUOTE_ACCEPTED"}:
			active_key = "quote_ready"
		if quote_status == "PAID" or bool(app.payment_confirmed):
			active_key = "payment_confirmed"
		if (app.current_stage or "").strip().lower() in {"in_preparation", "submitted", "decision_received", "closed"}:
			active_key = "in_preparation"
		if (app.current_stage or "").strip().lower() == "submitted":
			active_key = "submitted"
		if (app.current_stage or "").strip().lower() in {"closed"} or (app.application_status or "").strip().lower() == "completed":
			active_key = "completed"

		active_idx = 0
		for idx, step in enumerate(raw_steps):
			if step["key"] == active_key:
				active_idx = idx
				break

		timeline = []
		for idx, step in enumerate(raw_steps):
			state = "pending"
			if idx < active_idx:
				state = "done"
			elif idx == active_idx:
				state = "done" if active_key == "completed" else "active"

			timeline.append(
				{
					"key": step["key"],
					"label": step["label"],
					"timestamp": step["timestamp"],
					"state": state,
				}
			)

		return timeline

	raw_steps = [
		{"key": "registered", "timestamp": app.application_date or app.created_at},
		{"key": "email_confirmed", "timestamp": app.email_confirmed_at},
		{"key": "paid", "timestamp": app.payment_confirmed_at},
		{"key": "docs_received", "timestamp": docs_ts},
		{"key": "in_preparation", "timestamp": app.updated_at if app.current_stage in {"in_preparation", "submitted", "decision_received", "closed"} else None},
		{"key": "submitted", "timestamp": app.submission_date},
		{"key": "decision_received", "timestamp": app.approval_date},
		{"key": "closed", "timestamp": app.completion_date},
	]

	current_stage = (app.current_stage or "registered").lower()
	if current_stage not in TRACK_STAGE_ORDER:
		current_stage = "registered"
	current_idx = TRACK_STAGE_ORDER.index(current_stage)

	timeline = []
	for idx, step in enumerate(raw_steps):
		state = "pending"
		if idx < current_idx:
			state = "done"
		elif idx == current_idx:
			state = "done" if current_stage == "closed" else "active"

		timeline.append(
			{
				"key": step["key"],
				"label": TRACK_STAGE_LABELS.get(step["key"], step["key"]),
				"timestamp": step["timestamp"],
				"state": state,
			}
		)

	return timeline


def api_success(message, data=None, http_status=status.HTTP_200_OK):
	return Response(
		{
			"status": "success",
			"message": message,
			"data": data,
			"timestamp": timezone.now().isoformat(),
		},
		status=http_status,
	)


def api_error(message, error_code="BAD_REQUEST", http_status=status.HTTP_400_BAD_REQUEST):
	return Response(
		{
			"status": "error",
			"message": message,
			"error_code": error_code,
			"timestamp": timezone.now().isoformat(),
		},
		status=http_status,
	)


def get_or_create_core_user(auth_user):
	if not auth_user or not auth_user.is_authenticated:
		return None

	core_user, _ = User.objects.get_or_create(
		email=auth_user.email,
		defaults={
			"first_name": auth_user.first_name,
			"last_name": auth_user.last_name,
		},
	)
	return core_user


def customer_application_q(core_user) -> Q:
	"""Apps owned by the customer or started by them for a verified co-applicant."""
	return Q(user=core_user) | Q(created_by=core_user)


def customer_application_related_q(core_user, prefix: str = "application") -> Q:
	return Q(**{f"{prefix}__user": core_user}) | Q(**{f"{prefix}__created_by": core_user})


def ensure_applicant_account(email: str, full_name: str = "", phone: str = ""):
	"""Create or fetch AuthUser + core User so a verified co-applicant can log in later."""
	email = (email or "").strip()
	if not email:
		raise ValueError("email is required")

	auth_user = AuthUser.objects.filter(email__iexact=email).first()
	if not auth_user:
		base_username = (email.split("@")[0] or "user")[:100]
		username = base_username
		suffix = 1
		while AuthUser.objects.filter(username=username).exists():
			username = f"{base_username}{suffix}"[:150]
			suffix += 1
		parts = (full_name or "").strip().split(None, 1)
		auth_user = AuthUser(
			username=username,
			email=email,
			first_name=parts[0] if parts else "",
			last_name=parts[1] if len(parts) > 1 else "",
		)
		auth_user.set_unusable_password()
		auth_user.save()

	core_user = User.objects.filter(email__iexact=email).first()
	if not core_user:
		parts = (full_name or "").strip().split(None, 1)
		core_user = User.objects.create(
			email=auth_user.email or email,
			first_name=parts[0] if parts else (auth_user.first_name or ""),
			last_name=parts[1] if len(parts) > 1 else (auth_user.last_name or ""),
			phone_number=phone or "",
		)
	elif phone and not (core_user.phone_number or "").strip():
		core_user.phone_number = phone
		core_user.save(update_fields=["phone_number"])

	return auth_user, core_user


def resolve_application_owner_for_create(
	payer_core_user,
	*,
	applicant_email: str = "",
	applicant_name: str = "",
	applicant_mobile: str = "",
	verification_token: str = "",
):
	"""
	Same email as payer → payer owns the app.
	Different email → requires a valid OTP verification token; then applicant owns the app
	and payer is stored as created_by so both dashboards can see it.
	"""
	payer_email = (getattr(payer_core_user, "email", "") or "").strip().lower()
	email = (applicant_email or "").strip()
	if not email or email.lower() == payer_email:
		return payer_core_user, None

	token = (verification_token or "").strip()
	if not token:
		raise ValueError("Applicant email must be verified with OTP before creating this application.")

	payload = cache.get(_applicant_email_verified_cache_key(token))
	if not isinstance(payload, dict):
		raise ValueError("Applicant email verification expired. Please verify again.")
	if int(payload.get("payer_id") or 0) != int(payer_core_user.id):
		raise ValueError("Applicant email verification is invalid for this account.")
	if str(payload.get("email") or "").strip().lower() != email.lower():
		raise ValueError("Verified email does not match the applicant email.")

	_, owner = ensure_applicant_account(
		email,
		full_name=applicant_name or str(payload.get("full_name") or ""),
		phone=applicant_mobile or str(payload.get("mobile") or ""),
	)
	return owner, payer_core_user


_TERMINAL_APPLICATION_STATUSES = frozenset(
	{"completed", "dispatched", "delivered", "closed", "collected", "cancelled", "canceled", "rejected"}
)
_TERMINAL_APPLICATION_STAGES = frozenset({"closed", "decision_received"})
_TERMINAL_KANBAN_STAGES = frozenset({"DELIVERED", "CLOSED", "DECISION_RECEIVED", "COMPLETED", "DISPATCHED"})


def _normalize_person_key(value: str) -> str:
	return re.sub(r"\s+", " ", (value or "").strip().lower())


def _application_is_finished_for_duplicate(app: Application) -> bool:
	status = (getattr(app, "application_status", "") or "").strip().lower()
	if status in _TERMINAL_APPLICATION_STATUSES:
		return True
	stage = (getattr(app, "current_stage", "") or "").strip().lower()
	if stage in _TERMINAL_APPLICATION_STAGES:
		return True
	kanban = (getattr(app, "kanban_stage", "") or "").strip().upper()
	return kanban in _TERMINAL_KANBAN_STAGES


def find_duplicate_open_application(
	*,
	payer,
	owner_user,
	service,
	applicant_name: str = "",
):
	"""Block a second open case for the same applicant name + same service."""
	from core.utils.customer_name import extract_applicant_from_notes, resolve_application_customer_name

	if service is None:
		return None

	name_key = _normalize_person_key(applicant_name)
	if not name_key:
		return None

	owner_ids = {getattr(payer, "id", None), getattr(owner_user, "id", None)}
	owner_ids.discard(None)

	service_filter = Q(service=service)
	service_type = (getattr(service, "service_type", "") or "").strip()
	if service_type:
		service_filter |= Q(service__service_type=service_type)

	queryset = (
		Application.objects.filter(Q(user_id__in=owner_ids) | Q(created_by_id__in=owner_ids))
		.filter(service_filter)
		.select_related("service", "user")
		.order_by("-id")
	)

	for app in queryset:
		if _application_is_finished_for_duplicate(app):
			continue
		notes = getattr(app, "notes", "") or ""
		existing_name = _normalize_person_key(
			extract_applicant_from_notes(notes) or resolve_application_customer_name(app)
		)
		if existing_name and existing_name == name_key:
			return app
	return None


def generate_reference_number():
	from core.models import Application, ComboGroup, ReferenceSequence
	
	def _seed_reference(prefix):
		app_refs = Application.objects.filter(reference_number__startswith=prefix).values_list('reference_number', flat=True)
		combo_refs = ComboGroup.objects.filter(reference_number__startswith=prefix).values_list('reference_number', flat=True)
		max_seq = 0
		for ref in list(app_refs) + list(combo_refs):
			try:
				seq_part = int(ref.split('-')[-1])
				if seq_part > max_seq:
					max_seq = seq_part
			except (ValueError, IndexError):
				pass
		return max_seq

	prefix = timezone.now().strftime("FO-%Y%m")
	seq = ReferenceSequence.get_next(prefix, seed_fn=_seed_reference)
	return f"{prefix}-{seq:05d}"



def generate_order_number():
	from core.models import Order, ReferenceSequence
	
	def _seed_order(prefix):
		order_refs = Order.objects.filter(order_number__startswith=prefix).values_list('order_number', flat=True)
		max_seq = 0
		for ref in order_refs:
			try:
				seq_part = int(ref.split('-')[-1])
				if seq_part > max_seq:
					max_seq = seq_part
			except (ValueError, IndexError):
				pass
		return max_seq

	prefix = timezone.now().strftime("ORD-%Y%m")
	seq = ReferenceSequence.get_next(prefix, seed_fn=_seed_order)
	return f"{prefix}-{seq:05d}"


class RegisterAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def post(self, request):
		email = request.data.get("email", "").strip()
		otp = request.data.get("otp", "").strip()

		if not email:
			return api_error("Email is required.", error_code="VALIDATION_ERROR")
		if not otp:
			return api_error("OTP is required.", error_code="VALIDATION_ERROR")

		cached_otp = cache.get(_signup_otp_cache_key(email))
		if not cached_otp:
			return api_error("OTP expired or not requested.", error_code="OTP_EXPIRED", http_status=status.HTTP_400_BAD_REQUEST)
		if otp != cached_otp:
			return api_error("Invalid OTP.", error_code="INVALID_OTP", http_status=status.HTTP_400_BAD_REQUEST)

		register_payload = {
			"email": email,
			"password": request.data.get("password", ""),
			"first_name": request.data.get("first_name", ""),
			"last_name": request.data.get("last_name", ""),
			"phone_number": request.data.get("phone_number", ""),
			"country": request.data.get("country", ""),
		}

		serializer = RegisterSerializer(data=register_payload)
		if not serializer.is_valid():
			return api_error(serializer.errors, error_code="VALIDATION_ERROR")

		result = serializer.save()
		auth_user = result["auth_user"]
		core_user = result.get("core_user")
		refresh = RefreshToken.for_user(auth_user)
		auth_user.last_login = timezone.now()
		auth_user.save(update_fields=["last_login"])
		
		# Set last_activity on core user to initialize idle timeout
		if core_user:
			core_user.last_activity = timezone.now()
			core_user.save(update_fields=["last_activity"])
		
		cache.delete(_signup_otp_cache_key(email))
		cache.delete(f"signup_draft:{email}")

		latest_application = (
			Application.objects.filter(customer_application_q(core_user)).order_by("-created_at").only("id", "reference_number").first()
			if core_user
			else None
		)
		application_identifier = latest_application.reference_number if latest_application else f"APP-{auth_user.id}"
		try:
			send_mail(
				subject="FlyOCI - Registration Confirmed",
				message=(
					"Your registration is complete.\n"
					f"Application ID: {application_identifier}\n"
					"You can now continue in your FlyOCI dashboard."
				),
				from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
				recipient_list=[email],
				html_message=_render_email_html(
					title="Registration Confirmed",
					body_html=(
						"<p>Your registration is complete.</p>"
						f"<p>Application ID: <strong>{application_identifier}</strong></p>"
						"<p>You can now continue in your FlyOCI dashboard.</p>"
					),
					cta_label="Open Dashboard",
					cta_url=f"{getattr(settings, 'FRONTEND_BASE_URL', 'http://localhost:3000').rstrip('/')}/dashboard",
				),
				fail_silently=not settings.DEBUG,
			)
		except Exception as exc:
			logger.warning("Failed to send registration confirmation email for %s: %s", email, exc)

		return api_success(
			"User registered successfully.",
			{
				"user": AuthUserMeSerializer(auth_user).data,
				"tokens": {
					"access": str(refresh.access_token),
					"refresh": str(refresh),
				},
			},
			http_status=status.HTTP_201_CREATED,
		)


class RequestSignupOTPAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def post(self, request):
		from core.recaptcha import captcha_error_response

		captcha_fail = captcha_error_response(request)
		if captcha_fail:
			return captcha_fail

		email = request.data.get("email", "").strip()
		full_name = request.data.get("full_name", "").strip()
		mobile_number = request.data.get("mobile_number", "").strip()
		country_of_residence = request.data.get("country_of_residence", "").strip()
		if not email:
			return api_error("Email is required.", error_code="VALIDATION_ERROR")

		if AuthUser.objects.filter(email=email).exists():
			return api_error("Email is already registered.", error_code="EMAIL_EXISTS", http_status=status.HTTP_409_CONFLICT)

		otp = _generate_numeric_otp()
		cache.set(_signup_otp_cache_key(email), otp, timeout=SIGNUP_OTP_EXPIRY_MINUTES * 60)
		cache.set(
			f"signup_draft:{email}",
			{
				"full_name": full_name,
				"mobile_number": mobile_number,
				"country_of_residence": country_of_residence,
			},
			timeout=SIGNUP_OTP_EXPIRY_MINUTES * 60,
		)

		try:
			send_mail(
				subject="FlyOCI Signup OTP",
				message=f"Your FlyOCI signup OTP is {otp}. It expires in {SIGNUP_OTP_EXPIRY_MINUTES} minutes.",
				from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
				recipient_list=[email],
				html_message=_render_email_html(
					title="Signup OTP",
					body_html=(
						"<p>Your FlyOCI OTP code is:</p>"
						"<div style=\"text-align:center;margin:24px 0;\">"
						f"  <span style=\"font-size:36px;font-weight:800;letter-spacing:8px;color:#1a56db;background:#eef4ff;padding:16px 32px;border-radius:10px;display:inline-block;\">{otp}</span>"
						"</div>"
						f"<p style=\"color:#6b7d92;font-size:13px;\">Expires in {SIGNUP_OTP_EXPIRY_MINUTES} minutes. Do not share this code.</p>"
					),
				),
				fail_silently=False,
			)
		except Exception:
			logger.exception("Failed to send signup OTP email to %s", email)
			if settings.DEBUG:
				return api_success(
					"OTP generated (DEV mode: email unavailable).",
					{
						"email": email,
						"otp_expires_in_minutes": SIGNUP_OTP_EXPIRY_MINUTES,
						"otp": otp,
						"prefill": {
							"full_name": full_name,
							"mobile_number": mobile_number,
							"country_of_residence": country_of_residence,
						},
					},
				)
			return api_error("Failed to send signup OTP email.", error_code="SMTP_ERROR", http_status=status.HTTP_500_INTERNAL_SERVER_ERROR)

		return api_success(
			"Signup OTP sent.",
			{
				"email": email,
				"otp_expires_in_minutes": SIGNUP_OTP_EXPIRY_MINUTES,
				"prefill": {
					"full_name": full_name,
					"mobile_number": mobile_number,
					"country_of_residence": country_of_residence,
				},
			},
		)


class RequestLoginOTPAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def post(self, request):
		from core.recaptcha import captcha_error_response

		email = request.data.get("email", "").strip()
		is_resend = bool(request.data.get("resend"))

		if not email:
			return api_error("Email is required.", error_code="VALIDATION_ERROR")
		auth_user = AuthUser.objects.filter(email__iexact=email).first()
		if not auth_user:
			return api_error("Email not found. Please sign up first.", error_code="USER_NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		# First send needs captcha. Resend on the OTP screen can reuse the
		# captcha-ok flag so the checkbox is not copied onto the OTP form.
		captcha_ok = bool(cache.get(_login_otp_captcha_ok_key(auth_user.email)))
		if not (is_resend and captcha_ok):
			captcha_fail = captcha_error_response(request)
			if captcha_fail:
				return captcha_fail
			cache.set(
				_login_otp_captcha_ok_key(auth_user.email),
				"1",
				timeout=max(SIGNUP_OTP_EXPIRY_MINUTES * 60 * 2, 15 * 60),
			)

		otp = _generate_numeric_otp()
		cache.set(_login_otp_cache_key(auth_user.email), str(otp), timeout=SIGNUP_OTP_EXPIRY_MINUTES * 60)

		try:
			send_mail(
				subject="FlyOCI Login OTP",
				message=f"Your FlyOCI login OTP is {otp}. It expires in {SIGNUP_OTP_EXPIRY_MINUTES} minutes.",
				from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
				recipient_list=[email],
				html_message=_render_email_html(
					title="Login OTP",
					body_html=(
						"<p>Your FlyOCI OTP code is:</p>"
						"<div style=\"text-align:center;margin:24px 0;\">"
						f"  <span style=\"font-size:36px;font-weight:800;letter-spacing:8px;color:#1a56db;background:#eef4ff;padding:16px 32px;border-radius:10px;display:inline-block;\">{otp}</span>"
						"</div>"
						f"<p style=\"color:#6b7d92;font-size:13px;\">Expires in {SIGNUP_OTP_EXPIRY_MINUTES} minutes. Do not share this code.</p>"
					),
				),
				fail_silently=False,
			)
		except Exception:
			logger.exception("Failed to send login OTP email to %s", email)
			if settings.DEBUG:
				return api_success(
					"OTP generated (DEV mode: email unavailable).",
					{
						"email": email,
						"otp_expires_in_minutes": SIGNUP_OTP_EXPIRY_MINUTES,
						"otp": otp,
					},
				)
			return api_error("Failed to send login OTP email.", error_code="SMTP_ERROR", http_status=status.HTTP_500_INTERNAL_SERVER_ERROR)

		return api_success(
			"Login OTP sent.",
			{
				"email": email,
				"otp_expires_in_minutes": SIGNUP_OTP_EXPIRY_MINUTES,
			},
		)


class VerifyLoginOTPAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	@transaction.atomic
	def post(self, request):
		email = request.data.get("email", "").strip()
		otp = request.data.get("otp", "").strip()

		if not email:
			return api_error("Email is required.", error_code="VALIDATION_ERROR")
		if not otp:
			return api_error("OTP is required.", error_code="VALIDATION_ERROR")

		auth_user = AuthUser.objects.filter(email__iexact=email).first()
		if not auth_user:
			return api_error("Email not found. Please sign up first.", error_code="USER_NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		entered = str(otp).strip()
		cached_otp = cache.get(_login_otp_cache_key(auth_user.email))
		if not cached_otp:
			cached_otp = cache.get(_login_otp_cache_key(email))
		if not cached_otp:
			return api_error("OTP expired or not requested. Use Resend and enter the new code.", error_code="OTP_EXPIRED", http_status=status.HTTP_400_BAD_REQUEST)
		if entered != str(cached_otp).strip():
			return api_error("Invalid OTP.", error_code="INVALID_OTP", http_status=status.HTTP_400_BAD_REQUEST)

		refresh = RefreshToken.for_user(auth_user)
		auth_user.last_login = timezone.now()
		auth_user.save(update_fields=["last_login"])
		
		# Update last_activity on custom User model to reset idle timeout
		core_user = User.objects.filter(email__iexact=auth_user.email).first()
		if core_user:
			core_user.last_activity = timezone.now()
			core_user.save(update_fields=["last_activity"])
		
		cache.delete(_login_otp_cache_key(auth_user.email))
		cache.delete(_login_otp_cache_key(email))

		return api_success(
			"Login successful.",
			{
				"user": AuthUserMeSerializer(auth_user).data,
				"tokens": {
					"access": str(refresh.access_token),
					"refresh": str(refresh),
				},
			},
		)


class ApplicantEmailRequestOTPAPIView(APIView):
	"""Logged-in customer verifies a co-applicant email before assigning application ownership."""

	permission_classes = [permissions.IsAuthenticated]

	def post(self, request):
		core_user = get_or_create_core_user(request.user)
		if not core_user:
			return api_error("Authentication required.", error_code="UNAUTHORIZED", http_status=status.HTTP_401_UNAUTHORIZED)

		email = str(request.data.get("email") or "").strip()
		full_name = str(request.data.get("full_name") or "").strip()
		mobile = str(request.data.get("mobile") or request.data.get("mobile_number") or "").strip()

		if not email or "@" not in email:
			return api_error("A valid applicant email is required.", error_code="VALIDATION_ERROR")

		payer_email = (core_user.email or "").strip().lower()
		if email.lower() == payer_email:
			return api_success(
				"This email matches your account — no OTP required.",
				{
					"email": email,
					"already_owned": True,
					"otp_expires_in_minutes": 0,
				},
			)

		otp = _generate_numeric_otp()
		cache.set(
			_applicant_email_otp_cache_key(core_user.id, email),
			{"otp": otp, "full_name": full_name, "mobile": mobile},
			timeout=SIGNUP_OTP_EXPIRY_MINUTES * 60,
		)

		try:
			send_mail(
				subject="FlyOCI — Verify applicant email",
				message=(
					f"Your FlyOCI verification code is {otp}. "
					f"It expires in {SIGNUP_OTP_EXPIRY_MINUTES} minutes."
				),
				from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
				recipient_list=[email],
				html_message=_render_email_html(
					title="Verify applicant email",
					body_html=(
						"<p>Someone started a FlyOCI application listing you as an applicant. "
						"Enter this code to verify your email:</p>"
						"<div style=\"text-align:center;margin:24px 0;\">"
						f"  <span style=\"font-size:36px;font-weight:800;letter-spacing:8px;color:#1a56db;background:#eef4ff;padding:16px 32px;border-radius:10px;display:inline-block;\">{otp}</span>"
						"</div>"
						f"<p style=\"color:#6b7d92;font-size:13px;\">Expires in {SIGNUP_OTP_EXPIRY_MINUTES} minutes. Do not share this code.</p>"
					),
				),
				fail_silently=False,
			)
		except Exception:
			# Never surface the OTP in the API response — it must go to the applicant email only.
			return api_error(
				"Failed to send verification email. Please try again or contact support.",
				error_code="SMTP_ERROR",
				http_status=status.HTTP_500_INTERNAL_SERVER_ERROR,
			)

		return api_success(
			"Verification code sent to the applicant email.",
			{
				"email": email,
				"otp_expires_in_minutes": SIGNUP_OTP_EXPIRY_MINUTES,
				"already_owned": False,
			},
		)


class ApplicantEmailVerifyOTPAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	def post(self, request):
		core_user = get_or_create_core_user(request.user)
		if not core_user:
			return api_error("Authentication required.", error_code="UNAUTHORIZED", http_status=status.HTTP_401_UNAUTHORIZED)

		email = str(request.data.get("email") or "").strip()
		otp = str(request.data.get("otp") or "").strip()
		full_name = str(request.data.get("full_name") or "").strip()
		mobile = str(request.data.get("mobile") or request.data.get("mobile_number") or "").strip()

		if not email or "@" not in email:
			return api_error("A valid applicant email is required.", error_code="VALIDATION_ERROR")
		if not otp:
			return api_error("OTP is required.", error_code="VALIDATION_ERROR")

		payer_email = (core_user.email or "").strip().lower()
		if email.lower() == payer_email:
			return api_success(
				"This email matches your account — already verified.",
				{
					"email": email,
					"already_owned": True,
					"verification_token": "",
				},
			)

		cached = cache.get(_applicant_email_otp_cache_key(core_user.id, email))
		if not cached:
			return api_error(
				"OTP expired or not requested.",
				error_code="OTP_EXPIRED",
				http_status=status.HTTP_400_BAD_REQUEST,
			)

		cached_otp = cached.get("otp") if isinstance(cached, dict) else cached
		if str(cached_otp) != otp:
			return api_error("Invalid OTP.", error_code="INVALID_OTP", http_status=status.HTTP_400_BAD_REQUEST)

		if isinstance(cached, dict):
			full_name = full_name or str(cached.get("full_name") or "")
			mobile = mobile or str(cached.get("mobile") or "")

		ensure_applicant_account(email, full_name=full_name, phone=mobile)
		cache.delete(_applicant_email_otp_cache_key(core_user.id, email))

		token = secrets.token_urlsafe(32)
		cache.set(
			_applicant_email_verified_cache_key(token),
			{
				"email": email,
				"payer_id": core_user.id,
				"full_name": full_name,
				"mobile": mobile,
			},
			timeout=APPLICANT_EMAIL_VERIFIED_TTL_SECONDS,
		)

		return api_success(
			"Applicant email verified.",
			{
				"email": email,
				"already_owned": False,
				"verification_token": token,
				"expires_in_seconds": APPLICANT_EMAIL_VERIFIED_TTL_SECONDS,
			},
		)


class LoginAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def post(self, request):
		email = request.data.get("email", "").strip()
		password = request.data.get("password", "")

		if not email or not password:
			return api_error("Invalid credentials.", error_code="INVALID_CREDENTIALS", http_status=status.HTTP_401_UNAUTHORIZED)

		auth_user = AuthUser.objects.filter(email=email).first()
		if not auth_user:
			return api_error("Invalid credentials.", error_code="INVALID_CREDENTIALS", http_status=status.HTTP_401_UNAUTHORIZED)

		# Enforce case-sensitive email login even if DB collation is case-insensitive.
		if auth_user.email != email:
			return api_error("Invalid credentials.", error_code="INVALID_CREDENTIALS", http_status=status.HTTP_401_UNAUTHORIZED)

		user = authenticate(username=auth_user.username, password=password)
		if not user:
			return api_error("Invalid credentials.", error_code="INVALID_CREDENTIALS", http_status=status.HTTP_401_UNAUTHORIZED)

		token_serializer = TokenObtainPairSerializer(data={"username": user.username, "password": password})
		token_serializer.is_valid(raise_exception=True)

		# Update last_login and last_activity on successful authentication
		user.last_login = timezone.now()
		user.save(update_fields=["last_login"])
		
		core_user = User.objects.filter(email=email).first()
		if core_user:
			core_user.last_activity = timezone.now()
			core_user.save(update_fields=["last_activity"])

		return api_success(
			"Login successful.",
			{"user": AuthUserMeSerializer(user).data, "tokens": token_serializer.validated_data},
		)


class StaffAccessToken(AccessToken):
	lifetime = timedelta(days=365)


class StaffRefreshToken(RefreshToken):
	lifetime = timedelta(days=7)
	access_token_class = StaffAccessToken


class AdminAccessToken(AccessToken):
	lifetime = timedelta(days=365)


class AdminRefreshToken(RefreshToken):
	lifetime = timedelta(days=365)
	access_token_class = AdminAccessToken


def _get_client_ip(request) -> str | None:
	forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR", "")
	if forwarded_for:
		return forwarded_for.split(",")[0].strip()
	return request.META.get("REMOTE_ADDR")


def _log_staff_login_attempt(email: str, ip_address: str | None, success: bool) -> None:
	StaffLoginAttempt.objects.create(
		email=(email or "").strip().lower(),
		ip_address=ip_address,
		success=success,
	)
	staff_user = StaffUser.objects.filter(username=(email or "").strip().lower()).first()
	StaffAuditLog.objects.create(
		staff_user=staff_user,
		action="login_success" if success else "login_failed",
		target=f"username:{(email or '').strip().lower()}|status:{'success' if success else 'failed'}",
		ip_address=ip_address,
	)
	if not success:
		today = timezone.localdate().isoformat()
		normalized_email = (email or "").strip().lower() or "unknown"
		failed_for_user_today = StaffLoginAttempt.objects.filter(
			email=normalized_email,
			success=False,
			timestamp__date=timezone.localdate(),
		).count()
		severity = "critical" if failed_for_user_today >= 5 else "high"
		_upsert_admin_alert(
			key=f"security:failed-logins:{normalized_email}:{today}",
			alert_type="security",
			severity=severity,
			title=f"Failed staff login attempts: {normalized_email}",
			message=(
				f"{normalized_email} has {failed_for_user_today} failed login attempt(s) today."
			),
			source_reference=f"user:{normalized_email}",
			metadata={
				"failed_logins_today": failed_for_user_today,
				"user": normalized_email,
			},
		)

	from core.services.ip_security_service import evaluate_ip_after_request

	evaluate_ip_after_request(ip_address)


def _staff_lock_cache_key(username: str) -> str:
	return f"staff_login_lock:{(username or '').strip().lower()}"


def _is_staff_locked(username: str) -> bool:
	locked_until = cache.get(_staff_lock_cache_key(username))
	if not locked_until:
		return False
	return timezone.now() < locked_until


def _register_staff_failed_login(username: str) -> None:
	failed_count = StaffLoginAttempt.objects.filter(
		email=(username or "").strip().lower(),
		success=False,
		timestamp__gte=timezone.now() - timedelta(minutes=STAFF_LOCKOUT_MINUTES),
	).count()
	if failed_count >= STAFF_MAX_FAILED_ATTEMPTS:
		cache.set(
			_staff_lock_cache_key(username),
			timezone.now() + timedelta(minutes=STAFF_LOCKOUT_MINUTES),
			timeout=STAFF_LOCKOUT_MINUTES * 60,
		)


def _clear_staff_lock(username: str) -> None:
	cache.delete(_staff_lock_cache_key(username))


def _build_staff_reset_url(token: str) -> str:
	frontend_base = getattr(settings, "FRONTEND_BASE_URL", "http://localhost:3000").rstrip("/")
	return f"{frontend_base}/admin/reset-password?token={quote(token)}"


def _visible_activity_roles_for_viewer(viewer_role: str) -> list[str]:
	"""Return staff roles whose activity should be visible to the viewer role."""
	if viewer_role not in STAFF_NOTIFICATION_ROLE_ORDER:
		return []
	if viewer_role == "admin":
		return STAFF_NOTIFICATION_ROLE_ORDER

	viewer_index = STAFF_NOTIFICATION_ROLE_ORDER.index(viewer_role)
	return STAFF_NOTIFICATION_ROLE_ORDER[:viewer_index]


def _normalize_alert_role_targets(value) -> set[str]:
	if isinstance(value, str):
		normalized = value.strip().lower()
		return {normalized} if normalized else set()
	if isinstance(value, (list, tuple, set)):
		result: set[str] = set()
		for item in value:
			if isinstance(item, str):
				normalized = item.strip().lower()
				if normalized:
					result.add(normalized)
		return result
	return set()


def _extract_alert_target_roles(alert: AdminAlert) -> set[str]:
	metadata = getattr(alert, "metadata", {})
	if not isinstance(metadata, dict):
		return set()

	notify_roles = _normalize_alert_role_targets(metadata.get("notify_roles"))
	if notify_roles:
		return notify_roles

	audience = _normalize_alert_role_targets(metadata.get("audience"))
	if audience:
		return audience

	return set()


def _extract_alert_target_staff_id(alert: AdminAlert) -> int | None:
	metadata = getattr(alert, "metadata", {})
	if not isinstance(metadata, dict):
		return None
	raw = metadata.get("notify_staff_id")
	if raw is None:
		return None
	try:
		return int(raw)
	except (TypeError, ValueError):
		return None


def _can_staff_view_admin_alert(staff_user: StaffUser, alert: AdminAlert) -> bool:
	role = (getattr(staff_user, "role", "") or "").strip().lower()
	if role not in {"admin", "ops_manager", "case_processor", "reviewer", "support_agent"}:
		return False

	target_staff_id = _extract_alert_target_staff_id(alert)
	if target_staff_id is not None:
		return staff_user.id == target_staff_id

	explicit_target_roles = _extract_alert_target_roles(alert)
	if explicit_target_roles:
		return role in explicit_target_roles

	if role == "admin":
		return True
	if role == "ops_manager":
		return (getattr(alert, "alert_type", "") or "").strip().lower() in OPS_MANAGER_DEFAULT_ALERT_TYPES
	return False


def _deny_if_staff_lacks_application_access(user, application):
	"""Return a 404 response when isolated staff try to access another staffer's case."""
	if isinstance(user, StaffUser) and not staff_can_access_application(user, application):
		return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
	return None


def _deny_if_staff_lacks_task_access(user, task):
	"""Return a 404 response when non-managers try to access another staffer's task."""
	if isinstance(user, StaffUser) and not staff_can_access_task(user, task):
		return api_error("Task not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
	return None


def _current_kanban_for_app(app) -> str:
	"""Use the resolved pipeline stage (same as the staff UI), not a stale persisted column."""
	return ApplicationListCreateAPIView.resolve_kanban_stage_for_app(app)


def _deny_if_staff_cannot_advance_stage(user, application, requested_stage: str):
	"""Line staff cannot complete a pipeline step they do not currently own."""
	ok, message = staff_can_advance_kanban_stage(
		user,
		application,
		from_stage=_current_kanban_for_app(application),
		to_stage=requested_stage,
	)
	if not ok:
		return api_error(message, error_code="STAGE_NOT_ASSIGNED", http_status=status.HTTP_403_FORBIDDEN)
	return None


def _log_staff_audit_action(staff_user: StaffUser | None, action: str, target: str = "", ip_address: str | None = None) -> None:
	StaffAuditLog.objects.create(
		staff_user=staff_user,
		action=action,
		target=target,
		ip_address=ip_address,
	)


def _upsert_admin_alert(
	*,
	key: str,
	alert_type: str,
	severity: str,
	title: str,
	message: str,
	source_reference: str = "",
	metadata: dict | None = None,
) -> AdminAlert:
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
			"metadata": metadata or {},
			"occurrences": 1,
			"first_seen_at": now_ts,
			"last_seen_at": now_ts,
		},
	)

	if created:
		return alert

	alert.alert_type = alert_type
	alert.severity = severity
	alert.title = title
	alert.message = message
	alert.source_reference = source_reference
	alert.metadata = metadata or {}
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
	return alert


def _resolve_stale_admin_alerts(key_prefix: str, active_keys: set[str]) -> None:
	now_ts = timezone.now()
	(
		AdminAlert.objects.filter(key__startswith=key_prefix, status__in=["open", "acknowledged", "dismissed"])
		.exclude(key__in=active_keys)
		.update(status="resolved", resolved_at=now_ts, last_seen_at=now_ts)
	)


def _refresh_system_admin_alerts() -> None:
	now_ts = timezone.now()
	today = timezone.localdate()

	active_sla_keys: set[str] = set()
	active_stage_staff_keys: set[str] = set()
	active_stage_unassigned_keys: set[str] = set()
	stage_alert_definitions = [
		("audit_pending", "audit", "Assessment stage aging breach"),
		("docs_received", "document_review", "Document review stage aging breach"),
		("submitted", "submission", "Submission stage aging breach"),
	]
	for stage_key, stage_alert_name, title in stage_alert_definitions:
		stage_apps = Application.objects.select_related("service", "user").filter(current_stage=stage_key)
		breached = []
		for app in stage_apps:
			reference_time = _stage_reference_time(app, stage_key)
			age_hours = max((now_ts - (reference_time or app.created_at)).total_seconds() / 3600, 0)
			threshold_hours = _stage_alert_threshold_hours(app, stage_alert_name)
			if age_hours >= threshold_hours:
				customer_name = _applicant_name(app)
				breached.append(
					{
						"reference_number": app.reference_number,
						"file_number": app.reference_number,
						"age_hours": round(age_hours, 1),
						"threshold_hours": threshold_hours,
						"application_id": app.id,
						"customer_name": customer_name,
					}
				)
		if not breached:
			continue

		alert_key = f"sla:{stage_key}:{stage_alert_name}"
		active_sla_keys.add(alert_key)
		sample_cases = breached[:5]
		sample_label = ", ".join(
			f"{case.get('customer_name') or 'Customer'} ({case.get('file_number') or case.get('reference_number')})"
			for case in sample_cases
		)
		stage_label = stage_key.replace("_", " ")
		_upsert_admin_alert(
			key=alert_key,
			alert_type="sla_breach",
			severity="critical" if len(breached) >= 5 else "high",
			title=f"{title} — {len(breached)} case(s)",
			message=(
				f"{len(breached)} case(s) breached {stage_label} SLA. "
				f"Examples: {sample_label}."
			),
			source_reference=f"stage:{stage_key}",
			metadata={
				"stage": stage_key,
				"stage_alert_name": stage_alert_name,
				"breached_count": len(breached),
				"examples": sample_cases,
				"sample_cases": sample_cases,
				"breached_references": [c.get("reference_number") for c in breached[:10]],
				"file_reference": sample_cases[0].get("reference_number"),
				"customer_name": sample_cases[0].get("customer_name"),
				"file_number": sample_cases[0].get("reference_number"),
				"breach_kind": "stage_aging_summary",
				"notify_roles": ["admin", "ops_manager"],
			},
		)
		representative_threshold = breached[0].get("threshold_hours", ALERT_BREACH_HOURS_THRESHOLD)
		stage_keys = notify_application_stage_sla_breaches(
			stage_key=stage_key,
			stage_alert_name=stage_alert_name,
			breached_apps=breached,
			threshold_hours=int(representative_threshold),
		)
		for key in stage_keys:
			if key.startswith("sla-breach:stage-unassigned:"):
				active_stage_unassigned_keys.add(key)
			else:
				active_stage_staff_keys.add(key)

	_resolve_stale_admin_alerts("sla:", active_sla_keys)
	_resolve_stale_admin_alerts("sla-breach:stage-staff:", active_stage_staff_keys)
	_resolve_stale_admin_alerts("sla-breach:stage-unassigned:", active_stage_unassigned_keys)

	active_payment_keys: set[str] = set()
	failed_applications = Application.objects.filter(
		Q(audit_payment_status="failed") | Q(full_payment_status="failed")
	).only("id", "reference_number", "audit_payment_status", "full_payment_status", "notes")
	for app in failed_applications:
		customer_name = _applicant_name(app)
		if app.audit_payment_status == "failed":
			key = f"payment:failed:{app.id}:audit"
			active_payment_keys.add(key)
			_one_time_alert(
				key=key,
				alert_type="payment_pending",
				severity="high",
				title=f"Audit payment failed — {customer_name}",
				message=f"Audit payment failed for {customer_name} — File {app.reference_number}.",
				source_reference=app.reference_number,
				metadata={
					"application_id": app.id,
					"payment_flow": "audit",
					"customer_name": customer_name,
					"file_number": app.reference_number,
				},
			)
		if app.full_payment_status == "failed":
			key = f"payment:failed:{app.id}:full"
			active_payment_keys.add(key)
			_one_time_alert(
				key=key,
				alert_type="payment_pending",
				severity="high",
				title=f"Full payment failed — {customer_name}",
				message=f"Full payment failed for {customer_name} — File {app.reference_number}.",
				source_reference=app.reference_number,
				metadata={
					"application_id": app.id,
					"payment_flow": "full",
					"customer_name": customer_name,
					"file_number": app.reference_number,
				},
			)
	_resolve_stale_admin_alerts("payment:failed:", active_payment_keys)

	# Failed-login alerts are keyed per user/day and should remain until manually handled.

	stale_cases: list[dict] = []
	for app in Application.objects.select_related("service", "user").filter(
		current_stage="correction_requested",
		correction_requested_at__isnull=False,
	):
		if app.last_reuploaded_at and app.correction_requested_at and app.last_reuploaded_at > app.correction_requested_at:
			continue
		first_threshold = min(_correction_reminder_hours(app))
		age_hours = max((now_ts - app.correction_requested_at).total_seconds() / 3600, 0)
		if age_hours >= first_threshold:
			customer_name = _applicant_name(app)
			stale_cases.append(
				{
					"application_id": app.id,
					"file_number": app.reference_number,
					"reference": app.reference_number,
					"customer_name": customer_name,
				}
			)
	stale_count = len(stale_cases)
	if stale_count > 0:
		sample_cases = stale_cases[:5]
		sample_refs = [case["file_number"] for case in sample_cases]
		sample_label = ", ".join(
			f"{case['customer_name']} ({case['file_number']})" for case in sample_cases
		)
		_upsert_admin_alert(
			key="correction:stale-reupload",
			alert_type="correction",
			severity="medium" if stale_count < 10 else "high",
			title="Pending customer re-uploads",
			message=(
				f"{stale_count} customer(s) still need to re-upload documents. "
				f"Examples: {sample_label}."
			),
			source_reference="stage:correction_requested",
			metadata={
				"stale_count": stale_count,
				"sample_references": sample_refs,
				"sample_cases": sample_cases,
			},
		)
	else:
		_resolve_stale_admin_alerts("correction:", set())

	active_correction_reminder_keys: set[str] = set()
	for app in Application.objects.select_related("user").filter(
		current_stage="correction_requested",
		correction_requested_at__isnull=False,
	):
		marker = _current_correction_marker(app)
		reupload_at = app.last_reuploaded_at
		if reupload_at and app.correction_requested_at and reupload_at > app.correction_requested_at:
			continue

		age_hours = max((now_ts - app.correction_requested_at).total_seconds() / 3600, 0)
		thresholds = _correction_reminder_hours(app)
		final_threshold = max(thresholds)
		customer_name = _applicant_name(app)
		for threshold in thresholds:
			if age_hours < threshold:
				continue
			key = f"correction:reminder:{app.id}:{marker}:{threshold}"
			active_correction_reminder_keys.add(key)

			# ✅ Save alert FIRST, then send email
			severity = "critical" if threshold >= final_threshold else "medium"
			alert, created = AdminAlert.objects.get_or_create(
				key=key,
				defaults={
					"alert_type": "correction",
					"severity": severity,
					"status": "open",
					"title": (
						f"Final correction notice — {customer_name}"
						if threshold >= final_threshold
						else f"Correction reminder ({threshold}h) — {customer_name}"
					),
					"message": (
						f"Customer {customer_name} ({app.reference_number}) has not re-uploaded "
						f"documents after {threshold}h."
					),
					"source_reference": app.reference_number,
					"metadata": {
						"application_id": app.id,
						"threshold_hours": threshold,
						"customer_name": customer_name,
						"file_number": app.reference_number,
					},
					"occurrences": 1,
					"first_seen_at": timezone.now(),
					"last_seen_at": timezone.now(),
				},
			)

			# ✅ Only send email if alert was just created
			if not created:
				continue

			_send_correction_requested_email(app, reminder_hours=threshold)

			if threshold >= final_threshold:
				final_key = f"correction:ops-critical:{app.id}:{marker}"
				active_correction_reminder_keys.add(final_key)
				AdminAlert.objects.get_or_create(
					key=final_key,
					defaults={
						"alert_type": "correction",
						"severity": "critical",
						"status": "open",
						"title": f"Critical correction delay — {customer_name}",
						"message": (
							f"Customer {customer_name} ({app.reference_number}) has no re-upload after "
							f"{final_threshold}h from correction request."
						),
						"source_reference": app.reference_number,
						"metadata": {
							"application_id": app.id,
							"notify_roles": ["ops_manager"],
							"customer_name": customer_name,
							"file_number": app.reference_number,
							"threshold_hours": final_threshold,
						},
						"occurrences": 1,
						"first_seen_at": timezone.now(),
						"last_seen_at": timezone.now(),
					},
				)

	_resolve_stale_admin_alerts("correction:reminder:", active_correction_reminder_keys)
	_resolve_stale_admin_alerts("correction:ops-critical:", active_correction_reminder_keys)

	# High priority overdue tasks alert
	high_priority_overdue = (
		Task.objects.filter(
			priority__in=["high", "urgent"],
			deadline__isnull=False,
			deadline__lt=now_ts,
		)
		.exclude(status__in=["completed", "cancelled"])
		.select_related("application", "application__user", "assigned_staff")
	)

	high_priority_count = high_priority_overdue.count()
	if high_priority_count > 0:
		from core.services.sla_notification_service import required_action_for_task

		examples = []
		actions = []
		for task in high_priority_overdue[:8]:
			actions.append(required_action_for_task(task))
			app = task.application
			customer_name = _applicant_name(app) if app else ""
			assignee = ""
			if task.assigned_staff:
				assignee = (task.assigned_staff.full_name or task.assigned_staff.username or "").strip()
			examples.append(
				{
					"id": task.id,
					"priority": task.priority,
					"task_type": task.task_type,
					"deadline": task.deadline.isoformat() if task.deadline else None,
					"application__reference_number": getattr(app, "reference_number", None),
					"file_number": getattr(app, "reference_number", None),
					"customer_name": customer_name,
					"assigned_staff_name": assignee or "Unassigned",
					"required_action": required_action_for_task(task),
				}
			)
		unique_actions = list(dict.fromkeys(actions))
		action_summary = ", ".join(unique_actions[:4]) if unique_actions else "Clear overdue high-priority work"
		_upsert_admin_alert(
			key="tasks:high-priority-overdue",
			alert_type="sla_breach",
			severity="super_critical" if high_priority_count >= 3 else "critical",
			title=f"High priority overdue — {action_summary}",
			message=(
				f"{high_priority_count} high/urgent priority task(s) have passed their deadline. "
				f"Required action: {action_summary}."
			),
			source_reference="tasks:high_priority",
			metadata={
				"count": high_priority_count,
				"task_ids": examples,
				"required_action": action_summary,
				"required_actions": unique_actions,
			},
		)
	else:
		_resolve_stale_admin_alerts("tasks:", set())

	process_overdue_task_sla_notifications(now_ts=now_ts)




def _issue_staff_tokens(staff_user: StaffUser) -> dict:
	refresh = AdminRefreshToken() if staff_user.role == "admin" else StaffRefreshToken()
	refresh["user_id"] = staff_user.id
	refresh["staff_user_id"] = staff_user.id
	refresh["username"] = staff_user.username
	refresh["email"] = staff_user.email
	refresh["role"] = staff_user.role
	refresh["access_scope"] = staff_user.access_scope
	refresh["user_type"] = "staff"

	access = refresh.access_token
	access["user_id"] = staff_user.id
	access["staff_user_id"] = staff_user.id
	access["username"] = staff_user.username
	access["email"] = staff_user.email
	access["role"] = staff_user.role
	access["access_scope"] = staff_user.access_scope
	access["user_type"] = "staff"

	return {
		"access": str(access),
		"refresh": str(refresh),
	}


class AdminLoginAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def post(self, request):
		from core.recaptcha import captcha_error_response

		captcha_fail = captcha_error_response(request)
		if captcha_fail:
			return captcha_fail

		serializer = StaffAdminLoginSerializer(data=request.data)
		if not serializer.is_valid():
			return api_error(serializer.errors, error_code="VALIDATION_ERROR")

		username = serializer.validated_data["username"]
		password = serializer.validated_data["password"]
		ip_address = _get_client_ip(request)

		staff_user = StaffUser.objects.filter(username=username).first()
		if not staff_user:
			_log_staff_login_attempt(username, ip_address, False)
			return api_error("Invalid credentials.", error_code="INVALID_CREDENTIALS", http_status=status.HTTP_401_UNAUTHORIZED)
	# Admin should never be locked
		if staff_user.role != "admin" and staff_user.is_locked:
			_log_staff_login_attempt(username, ip_address, False)
			return api_error("Account locked.", error_code="ACCOUNT_LOCKED", http_status=status.HTTP_403_FORBIDDEN)

		# Auto-unlock admin if somehow locked
		if staff_user.role == "admin" and staff_user.is_locked:
			staff_user.is_locked = False
			staff_user.locked_at = None
			staff_user.failed_login_attempts = 0
			staff_user.save(update_fields=["is_locked", "locked_at", "failed_login_attempts"])


		if not staff_user.check_password(password):
			_log_staff_login_attempt(username, ip_address, False)
			locked = False
			if staff_user.role != "admin":
				locked = register_failed_staff_login(staff_user, ip_address)

			if locked:
				StaffAuditLog.objects.create(
					staff_user=staff_user,
					action="account_locked",
					target=f"username:{staff_user.username}|status:locked",
					ip_address=ip_address,
				)
				return api_error("Account locked.", error_code="ACCOUNT_LOCKED", http_status=status.HTTP_403_FORBIDDEN)
			return api_error("Invalid credentials.", error_code="INVALID_CREDENTIALS", http_status=status.HTTP_401_UNAUTHORIZED)

		if not staff_user.is_active:
			return api_error(
				"This staff account is inactive. Ask an admin to reactivate it.",
				error_code="ACCOUNT_INACTIVE",
				http_status=status.HTTP_403_FORBIDDEN,
			)
		staff_user.last_login = timezone.now()
		staff_user.last_login_ip = ip_address
		staff_user.save(update_fields=["last_login", "last_login_ip"])
		reset_failed_staff_logins(staff_user)
		clear_staff_auto_logout(staff_user)
		record_staff_activity(staff_user)
		tokens = _issue_staff_tokens(staff_user)
		_log_staff_login_attempt(username, ip_address, True)
		return api_success(
			"Admin login successful.",
			{
				"staff_user": {
					"id": staff_user.id,
					"full_name": staff_user.full_name,
					"username": staff_user.username,
					"email": staff_user.email,
					"role": staff_user.role,
					"access_scope": staff_user.access_scope,
				},
				"tokens": tokens,
				"token_expiry": {
					"access_minutes": 5256000 if staff_user.role == "admin" else 30,
					"refresh_hours": 87600 if staff_user.role == "admin" else 8,
				},
			},
		)




class AdminLoginVerifyOTPAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def post(self, request):
		username = str(request.data.get("username", "")).strip().lower()
		otp_code = str(request.data.get("otp", "")).strip()
		if not username:
			return api_error("Username is required.", error_code="VALIDATION_ERROR")
		if not otp_code:
			return api_error("OTP is required.", error_code="VALIDATION_ERROR")

		staff_user = StaffUser.objects.filter(username=username).first()
		if not staff_user:
			return api_error("Invalid credentials.", error_code="INVALID_CREDENTIALS", http_status=status.HTTP_401_UNAUTHORIZED)

		otp = verify_staff_otp(staff_user=staff_user, otp_code=otp_code, action_type="LOGIN")
		if not otp:
			return api_error("Invalid OTP.", error_code="INVALID_OTP", http_status=status.HTTP_400_BAD_REQUEST)
		if otp.is_expired:
			return api_error("OTP expired.", error_code="OTP_EXPIRED", http_status=status.HTTP_400_BAD_REQUEST)

		staff_user.last_login = timezone.now()
		staff_user.last_login_ip = _get_client_ip(request)
		staff_user.save(update_fields=["last_login", "last_login_ip"])
		clear_staff_auto_logout(staff_user)
		record_staff_activity(staff_user)
		tokens = _issue_staff_tokens(staff_user)
		_log_staff_login_attempt(username, _get_client_ip(request), True)
		return api_success(
			"Admin login successful.",
			{
				"staff_user": {
					"id": staff_user.id,
					"full_name": staff_user.full_name,
					"username": staff_user.username,
					"email": staff_user.email,
					"role": staff_user.role,
					"access_scope": staff_user.access_scope,
				},
				"tokens": tokens,
				"token_expiry": {
					"access_minutes": 30,
					"refresh_hours": 8,
				},
			},
		)




class RequestSensitiveActionOTPAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [StaffRolePermission]
	allowed_staff_roles = ["admin", "ops_manager"]

	def post(self, request):
		staff_user = request.user if isinstance(request.user, StaffUser) else None
		if not staff_user:
			return api_error("Access denied for your role", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)
		otp = create_staff_otp(staff_user=staff_user, action_type="SENSITIVE_ACTION")
		return api_success(
			"OTP sent to your email.",
			{"otp_required": True, "otp_expires_in_minutes": 5, "dev_otp": otp.otp_code if settings.DEBUG else None},
		)


class VerifySensitiveActionOTPAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [StaffRolePermission]
	allowed_staff_roles = ["admin", "ops_manager"]

	def post(self, request):
		staff_user = request.user if isinstance(request.user, StaffUser) else None
		if not staff_user:
			return api_error("Access denied for your role", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)
		otp_code = str(request.data.get("otp", "")).strip()
		if not otp_code:
			return api_error("OTP is required.", error_code="VALIDATION_ERROR")
		otp = verify_staff_otp(staff_user=staff_user, otp_code=otp_code, action_type="SENSITIVE_ACTION")
		if not otp:
			return api_error("Invalid OTP.", error_code="INVALID_OTP", http_status=status.HTTP_400_BAD_REQUEST)
		if otp.is_expired:
			return api_error("OTP expired.", error_code="OTP_EXPIRED", http_status=status.HTTP_400_BAD_REQUEST)
		mark_sensitive_action_confirmed(staff_user=staff_user, action_type="SENSITIVE_ACTION")
		return api_success("OTP verified successfully.")


class AdminStaffUnlockAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [StaffRolePermission]
	allowed_staff_roles = ["admin"]
	required_module = "staff"

	def post(self, request, staff_id: int):
		target_staff = StaffUser.objects.filter(id=staff_id).first()
		if not target_staff:
			return api_error("Staff user not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		unlock_staff_account(staff_user=target_staff, unlocked_by=request.user if isinstance(request.user, StaffUser) else target_staff, ip_address=_get_client_ip(request))
		return api_success("Staff account unlocked successfully.")


def _creator_can_assign_role(creator_role: str, target_role: str) -> bool:
	return creator_role == "admin"


class AdminStaffCreateAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [StaffRolePermission]
	allowed_staff_roles = ["admin"]
	required_module = "staff"

	def post(self, request):
		serializer = StaffUserCreateSerializer(data=request.data)
		if not serializer.is_valid():
			return api_error(serializer.errors, error_code="VALIDATION_ERROR")

		creator: StaffUser = request.user
		ip_address = _get_client_ip(request)
		target_role = serializer.validated_data["role"]
		if not _creator_can_assign_role(creator.role, target_role):
			return api_error("Access denied for your role", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)
		if target_role == "admin" and StaffUser.objects.filter(role="admin", is_active=True).exists():
			return api_error(
				"Only one active admin is allowed. Deactivate or change existing admin role first.",
				error_code="VALIDATION_ERROR",
				http_status=status.HTTP_400_BAD_REQUEST,
			)

		raw_password = serializer.validated_data["password"]
		staff_user = StaffUser(
			full_name=serializer.validated_data["full_name"],
			username=serializer.validated_data["username"],
			email=serializer.validated_data.get("email"),
			phone=serializer.validated_data.get("phone", ""),
			role=target_role,
			access_scope=serializer.validated_data.get("access_scope", "all"),
			is_active=True,
			created_by=creator,
		)
		staff_user.set_password(raw_password)
		staff_user.save()
		_log_staff_audit_action(
			staff_user=creator,
			action="created_user",
			target=f"staff_id:{staff_user.id}|role:{staff_user.role}",
			ip_address=ip_address,
		)

		if staff_user.email:
			try:
				send_mail(
					subject="FlyOCI Staff Account Created",
					message=(
						f"Hello {staff_user.full_name},\n\n"
						f"Your staff account has been created.\n"
						f"Username: {staff_user.username}\n"
						f"Role: {staff_user.role}\n"
						"Your account is now active."
					),
					from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
					recipient_list=[staff_user.email],
					html_message=_render_email_html(
						title="Staff Account Created",
						body_html=(
							f"<p>Hello {staff_user.full_name},</p>"
							"<p>Your staff account has been created.</p>"
							f"<p>Username: <strong>{staff_user.username}</strong></p>"
							f"<p>Role: <strong>{staff_user.role}</strong></p>"
							"<p>Your account is now active.</p>"
						),
					),
					fail_silently=False,
				)
			except Exception:
				return api_error("Staff user created, but failed to send temporary password email.", error_code="SMTP_ERROR", http_status=status.HTTP_500_INTERNAL_SERVER_ERROR)

		return api_success(
			"Staff user created successfully.",
			{
				"staff_user": StaffUserPublicSerializer(staff_user).data,
			},
			http_status=status.HTTP_201_CREATED,
		)


class AdminStaffListAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [StaffRolePermission]
	allowed_staff_roles = ["admin", "ops_manager", "case_processor", "reviewer", "support_agent"]

	def get(self, request):
		queryset = StaffUser.objects.all().order_by("full_name")

		# Assignee pickers can request active-only; staff management lists everyone.
		active_only = str(request.query_params.get("active_only") or "").strip().lower() in {"1", "true", "yes"}
		if active_only:
			queryset = queryset.filter(is_active=True)

		status_filter = str(request.query_params.get("status") or "").strip().lower()
		if status_filter == "active":
			queryset = queryset.filter(is_active=True)
		elif status_filter == "inactive":
			queryset = queryset.filter(is_active=False)

		exclude_admin = str(request.query_params.get("exclude_admin") or "").strip().lower() in {"1", "true", "yes"}
		if exclude_admin:
			queryset = queryset.exclude(role="admin")

		rows = list(queryset)
		# Summary counts for the same scoped set (before status slice for KPIs).
		# When status is applied, KPIs should still reflect full scoped totals.
		summary_qs = StaffUser.objects.all()
		if exclude_admin:
			summary_qs = summary_qs.exclude(role="admin")
		if active_only:
			summary_qs = summary_qs.filter(is_active=True)
		total = summary_qs.count()
		active = summary_qs.filter(is_active=True).count()
		inactive = total - active

		return api_success(
			"Staff users fetched successfully.",
			{
				"staff_users": StaffUserPublicSerializer(rows, many=True).data,
				"summary": {
					"total": total,
					"active": active,
					"inactive": inactive,
				},
			},
		)


class AdminStaffUpdateAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [StaffRolePermission]
	allowed_staff_roles = ["admin"]
	required_module = "staff"

	def patch(self, request, staff_id):
		staff_user = StaffUser.objects.filter(id=staff_id).first()
		if not staff_user:
			return api_error("Staff user not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		ip_address = _get_client_ip(request)

		serializer = StaffUserUpdateSerializer(data=request.data)
		if not serializer.is_valid():
			return api_error(serializer.errors, error_code="VALIDATION_ERROR")

		validated = serializer.validated_data
		role_before = staff_user.role
		if "email" in validated and validated["email"]:
			if StaffUser.objects.filter(email=validated["email"]).exclude(id=staff_user.id).exists():
				return api_error("A staff user with this email already exists.", error_code="VALIDATION_ERROR")

		if validated.get("role") == "admin" and not (staff_user.role == "admin" and staff_user.is_active):
			if StaffUser.objects.filter(role="admin", is_active=True).exclude(id=staff_user.id).exists():
				return api_error(
					"Only one active admin is allowed. Deactivate or change existing admin role first.",
					error_code="VALIDATION_ERROR",
					http_status=status.HTTP_400_BAD_REQUEST,
				)

		if "full_name" in validated:
			staff_user.full_name = validated["full_name"].strip()
		if "username" in validated and validated["username"]:
			username = validated["username"].strip()
			if StaffUser.objects.filter(username=username).exclude(id=staff_user.id).exists():
				return api_error("A staff user with this username already exists.", error_code="VALIDATION_ERROR")
			staff_user.username = username
		if "email" in validated:
			staff_user.email = validated["email"]
		if "phone" in validated:
			staff_user.phone = validated["phone"].strip()
		if "role" in validated:
			staff_user.role = validated["role"]
		if "access_scope" in validated:
			staff_user.access_scope = validated["access_scope"]
		if "is_active" in validated:
			staff_user.is_active = validated["is_active"]

		staff_user.save(update_fields=["full_name", "username", "email", "phone", "role", "access_scope", "is_active"])
		if "role" in validated and role_before != staff_user.role:
			_log_staff_audit_action(
				staff_user=request.user,
				action="changed_role",
				target=f"staff_id:{staff_user.id}|from:{role_before}|to:{staff_user.role}",
				ip_address=ip_address,
			)
		if any(field in validated for field in ["full_name", "username", "email", "phone", "access_scope", "is_active"]):
			_log_staff_audit_action(
				staff_user=request.user,
				action="updated_user",
				target=f"staff_id:{staff_user.id}",
				ip_address=ip_address,
			)
		return api_success("Staff user updated successfully.", {"staff_user": StaffUserPublicSerializer(staff_user).data})


class AdminStaffDeactivateAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [StaffRolePermission]
	allowed_staff_roles = ["admin"]
	required_module = "staff"

	def delete(self, request, staff_id):
		staff_user = StaffUser.objects.filter(id=staff_id).first()
		if not staff_user:
			return api_error("Staff user not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		ip_address = _get_client_ip(request)

		staff_user.is_active = False
		staff_user.save(update_fields=["is_active"])
		_log_staff_audit_action(
			staff_user=request.user,
			action="deactivated_user",
			target=f"staff_id:{staff_user.id}",
			ip_address=ip_address,
		)
		return api_success("Staff user deactivated successfully.", {"staff_user_id": staff_user.id, "is_active": staff_user.is_active})


class AdminStaffDeleteAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [StaffRolePermission]
	allowed_staff_roles = ["admin"]
	required_module = "staff"

	def delete(self, request, staff_id):
		staff_user = StaffUser.objects.filter(id=staff_id).first()
		if not staff_user:
			return api_error("Staff user not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		if request.user.id == staff_user.id:
			return api_error("You cannot delete your own account.", error_code="VALIDATION_ERROR")
		if staff_user.role == "admin":
			active_admin_count = StaffUser.objects.filter(role="admin", is_active=True).count()
			if staff_user.is_active and active_admin_count <= 1:
				return api_error(
					"At least one active admin is required.",
					error_code="VALIDATION_ERROR",
					http_status=status.HTTP_400_BAD_REQUEST,
				)

		_log_staff_audit_action(
			staff_user=request.user,
			action="deleted_user",
			target=f"staff_id:{staff_user.id}|username:{staff_user.username}",
			ip_address=_get_client_ip(request),
		)
		staff_user.delete()
		return api_success("Staff user deleted successfully.")


class AdminStaffResetPasswordAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [StaffRolePermission]
	allowed_staff_roles = ["admin"]
	required_module = "staff"

	def post(self, request, staff_id):
		staff_user = StaffUser.objects.filter(id=staff_id).first()
		if not staff_user:
			return api_error("Staff user not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		new_password = (request.data.get("new_password") or "").strip()
		if not new_password:
			return api_error("new_password is required.", error_code="VALIDATION_ERROR")
		try:
			validate_password(new_password)
		except DjangoValidationError as err:
			return api_error({"new_password": err.messages}, error_code="VALIDATION_ERROR")

		staff_user.set_password(new_password)
		staff_user.save(update_fields=["password"])
		_log_staff_audit_action(
			staff_user=request.user,
			action="reset_password",
			target=f"staff_id:{staff_user.id}|username:{staff_user.username}",
			ip_address=_get_client_ip(request),
		)
		return api_success("Staff password reset successfully.")


class StaffChangePasswordAPIView(APIView):
	"""Allow any logged-in staff user to change their own password."""

	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [StaffRolePermission]

	def post(self, request):
		staff_user = request.user
		current_password = request.data.get("current_password") or ""
		new_password = (request.data.get("new_password") or "").strip()

		if not current_password or not new_password:
			return api_error(
				"current_password and new_password are required.",
				error_code="VALIDATION_ERROR",
			)

		if not staff_user.check_password(current_password):
			return api_error(
				"Current password is incorrect.",
				error_code="INVALID_PASSWORD",
				http_status=status.HTTP_400_BAD_REQUEST,
			)

		if current_password == new_password:
			return api_error(
				"New password must be different from the current password.",
				error_code="VALIDATION_ERROR",
			)

		try:
			validate_password(new_password)
		except DjangoValidationError as err:
			return api_error({"new_password": err.messages}, error_code="VALIDATION_ERROR")

		staff_user.set_password(new_password)
		staff_user.reset_token = ""
		staff_user.reset_token_expires = None
		staff_user.save(update_fields=["password", "reset_token", "reset_token_expires"])
		_clear_staff_lock(staff_user.username)
		_log_staff_audit_action(
			staff_user=staff_user,
			action="changed_own_password",
			target=f"username:{staff_user.username}",
			ip_address=_get_client_ip(request),
		)
		return api_success("Password changed successfully.")


class StaffForgotPasswordRequestAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def post(self, request):
		from core.recaptcha import captcha_error_response

		captcha_fail = captcha_error_response(request)
		if captcha_fail:
			return captcha_fail

		email = (request.data.get("email") or "").strip().lower()
		if not email:
			return api_error("Email is required.", error_code="VALIDATION_ERROR")

		staff_user = StaffUser.objects.filter(email=email, is_active=True).first()
		if not staff_user:
			return api_success("If an account exists, a reset link has been sent.")

		token = secrets.token_urlsafe(32)
		staff_user.reset_token = token
		staff_user.reset_token_expires = timezone.now() + timedelta(minutes=STAFF_RESET_LINK_EXPIRY_MINUTES)
		staff_user.save(update_fields=["reset_token", "reset_token_expires"])

		reset_url = _build_staff_reset_url(token)
		try:
			send_mail(
				subject="FlyOCI Staff Password Reset",
				message=(
					f"Hello {staff_user.full_name},\n\n"
					"Use the link below to reset your staff account password:\n"
					f"{reset_url}\n\n"
					f"This link expires in {STAFF_RESET_LINK_EXPIRY_MINUTES} minutes."
				),
				from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
				recipient_list=[staff_user.email],
				html_message=_render_email_html(
					title="Staff Password Reset",
					body_html=(
						f"<p>Hello {staff_user.full_name},</p>"
						f"<p>This link expires in {STAFF_RESET_LINK_EXPIRY_MINUTES} minutes.</p>"
					),
					cta_label="Reset Password",
					cta_url=reset_url,
				),
				fail_silently=False,
			)
		except Exception:
			return api_error("Failed to send password reset email.", error_code="SMTP_ERROR", http_status=status.HTTP_500_INTERNAL_SERVER_ERROR)

		_log_staff_audit_action(
			staff_user=staff_user,
			action="requested_password_reset",
			target=f"username:{staff_user.username}",
			ip_address=_get_client_ip(request),
		)
		return api_success("If an account exists, a reset link has been sent.")


class StaffForgotPasswordConfirmAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def post(self, request):
		token = (request.data.get("token") or "").strip()
		new_password = (request.data.get("new_password") or "").strip()
		if not token or not new_password:
			return api_error("token and new_password are required.", error_code="VALIDATION_ERROR")

		staff_user = StaffUser.objects.filter(reset_token=token, is_active=True).first()
		if not staff_user or not staff_user.reset_token_expires or timezone.now() > staff_user.reset_token_expires:
			return api_error("Reset link is invalid or expired.", error_code="INVALID_OR_EXPIRED_TOKEN")

		try:
			validate_password(new_password)
		except DjangoValidationError as err:
			return api_error({"new_password": err.messages}, error_code="VALIDATION_ERROR")

		staff_user.set_password(new_password)
		staff_user.reset_token = ""
		staff_user.reset_token_expires = None
		staff_user.save(update_fields=["password", "reset_token", "reset_token_expires"])
		_clear_staff_lock(staff_user.username)
		_log_staff_audit_action(
			staff_user=staff_user,
			action="password_reset_completed",
			target=f"username:{staff_user.username}",
			ip_address=_get_client_ip(request),
		)

		return api_success("Password reset successfully. You can now login.")

from django.db.models import Count, Q, Avg

class AdminDashboardOverviewAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [StaffRolePermission]
	allowed_staff_roles = ["admin", "ops_manager", "case_processor", "reviewer", "support_agent"]

	def get(self, request):

		viewer_role = getattr(request.user, "role", "")
		is_admin_viewer = viewer_role == "admin"
		today = timezone.localdate()
		seven_days_ago = today - timedelta(days=6)

		lead_model_total = Lead.objects.count()
		lead_model_today = Lead.objects.filter(created_at__date=today).count()
		lead_model_converted = Lead.objects.filter(status="converted").count()

		application_total = Application.objects.count()
		application_today = Application.objects.filter(created_at__date=today).count()
		application_converted = Application.objects.filter(
			Q(payment_confirmed=True) | Q(full_payment_status="paid")
		).count()

		total_leads = max(lead_model_total, application_total)
		todays_leads = max(lead_model_today, application_today)
		converted_leads = max(lead_model_converted, application_converted)
		conversion_pct = round((converted_leads / total_leads) * 100, 1) if total_leads else 0.0

		paid_orders = Order.objects.filter(order_status="paid")
		order_revenue_today = paid_orders.filter(updated_at__date=today).aggregate(total=Sum("final_amount"))["total"] or Decimal("0")
		pending_order_payments = Order.objects.filter(order_status="pending").aggregate(total=Sum("final_amount"))["total"] or Decimal("0")
		avg_ticket_size = paid_orders.aggregate(avg=Avg("final_amount"))["avg"] or Decimal("0")

		non_evisa_filter = ~Q(case_type="evisa") & ~Q(service__service_type__startswith="evisa")
		order_app_ids = paid_order_application_ids()
		audit_paid_non_evisa_apps = Application.objects.filter(
			non_evisa_filter,
			audit_fee_paid=True,
			audit_fee_paid_at__isnull=False,
		)
		full_paid_non_evisa_apps = Application.objects.select_related("service").filter(
			non_evisa_filter,
			Q(payment_confirmed=True) | Q(full_payment_status="paid"),
			payment_confirmed_at__isnull=False,
		).exclude(id__in=order_app_ids)

		def _full_payment_amount_major(app: Application) -> Decimal:
			return full_payment_amount_major(app)

		audit_revenue_today = sum(
			(Decimal(app.audit_fee_pence or 0) / Decimal("100"))
			for app in audit_paid_non_evisa_apps.filter(audit_fee_paid_at__date=today).only("audit_fee_pence")
		)
		full_revenue_today = sum(
			_full_payment_amount_major(app)
			for app in full_paid_non_evisa_apps.filter(payment_confirmed_at__date=today)
		)
		revenue_today = order_revenue_today + audit_revenue_today + full_revenue_today

		pending_non_evisa_due = sum(
			(Decimal(app.amount_due_pence or 0) / Decimal("100"))
			for app in Application.objects.filter(
				non_evisa_filter,
				payment_confirmed=False,
				amount_due_pence__gt=0,
			)
		)
		pending_payments = pending_order_payments + pending_non_evisa_due

		daily_rows = (
			paid_orders.filter(updated_at__date__gte=seven_days_ago)
			.annotate(day=TruncDate("updated_at"))
			.values("day")
			.annotate(total=Sum("final_amount"))
		)
		daily_map = {row["day"]: float(row["total"] or 0) for row in daily_rows}
		for app in audit_paid_non_evisa_apps.filter(audit_fee_paid_at__date__gte=seven_days_ago).only("audit_fee_paid_at", "audit_fee_pence"):
			if not app.audit_fee_paid_at:
				continue
			paid_day = timezone.localdate(app.audit_fee_paid_at)
			daily_map[paid_day] = daily_map.get(paid_day, 0.0) + float(Decimal(app.audit_fee_pence or 0) / Decimal("100"))
		for app in full_paid_non_evisa_apps.filter(payment_confirmed_at__date__gte=seven_days_ago).only("payment_confirmed_at", "service_total_pence", "audit_credit_pence", "service__total_fee"):
			if not app.payment_confirmed_at:
				continue
			paid_day = timezone.localdate(app.payment_confirmed_at)
			daily_map[paid_day] = daily_map.get(paid_day, 0.0) + float(_full_payment_amount_major(app))
		daily_revenue = []
		running_actuals = []
		for offset in range(7):
			date_value = seven_days_ago + timedelta(days=offset)
			actual = round(daily_map.get(date_value, 0.0), 2)
			running_actuals.append(actual)
			window = running_actuals[-3:]
			expected = round(sum(window) / len(window), 2) if window else 0.0
			daily_revenue.append(
				{
					"day": format_day_chart_label(date_value),
					"day_key": date_value.isoformat(),
					"actual": actual,
					"expected": expected,
				}
			)

		month_cursor = today.replace(day=1)
		month_starts = []
		for _ in range(6):
			month_starts.append(month_cursor)
			if month_cursor.month == 1:
				month_cursor = month_cursor.replace(year=month_cursor.year - 1, month=12)
			else:
				month_cursor = month_cursor.replace(month=month_cursor.month - 1)
		month_starts = list(reversed(month_starts))

		monthly_rows = (
			paid_orders.filter(updated_at__date__gte=month_starts[0])
			.annotate(month=TruncMonth("updated_at"))
			.values("month")
			.annotate(total=Sum("final_amount"))
		)
		monthly_map = {row["month"].date().replace(day=1): float(row["total"] or 0) for row in monthly_rows if row["month"]}
		for app in audit_paid_non_evisa_apps.filter(audit_fee_paid_at__date__gte=month_starts[0]).only("audit_fee_paid_at", "audit_fee_pence"):
			if not app.audit_fee_paid_at:
				continue
			paid_month = timezone.localdate(app.audit_fee_paid_at).replace(day=1)
			monthly_map[paid_month] = monthly_map.get(paid_month, 0.0) + float(Decimal(app.audit_fee_pence or 0) / Decimal("100"))
		for app in full_paid_non_evisa_apps.filter(payment_confirmed_at__date__gte=month_starts[0]).only("payment_confirmed_at", "service_total_pence", "audit_credit_pence", "service__total_fee"):
			if not app.payment_confirmed_at:
				continue
			paid_month = timezone.localdate(app.payment_confirmed_at).replace(day=1)
			monthly_map[paid_month] = monthly_map.get(paid_month, 0.0) + float(_full_payment_amount_major(app))
		monthly_revenue = [
			{
				"month": format_month_chart_label(m),
				"month_key": m.isoformat(),
				"revenue": round(monthly_map.get(m, 0.0), 2),
			}
			for m in month_starts
		]

		service_rows = paid_orders.values("application__service__service_name").annotate(total=Sum("final_amount"))
		service_amounts: dict[str, Decimal] = {}
		for row in service_rows:
			service_name = row.get("application__service__service_name") or "Other"
			service_amounts[service_name] = service_amounts.get(service_name, Decimal("0")) + Decimal(str(row.get("total") or 0))

		for app in full_paid_non_evisa_apps.only("service_total_pence", "audit_credit_pence", "service__service_name"):
			service_name = getattr(getattr(app, "service", None), "service_name", "") or "Other"
			service_amounts[service_name] = service_amounts.get(service_name, Decimal("0")) + _full_payment_amount_major(app)

		audit_revenue_total = sum(
			(Decimal(app.audit_fee_pence or 0) / Decimal("100"))
			for app in audit_paid_non_evisa_apps.only("audit_fee_pence")
		)
		if audit_revenue_total > Decimal("0"):
			service_amounts["Assessment Fee"] = service_amounts.get("Assessment Fee", Decimal("0")) + audit_revenue_total

		service_revenue_breakdown = build_service_revenue_breakdown(service_amounts)

		pipeline_rows = Application.objects.values("current_stage").annotate(total=Count("id"))
		pipeline_map = {row["current_stage"]: row["total"] for row in pipeline_rows}
		pipeline_stage_labels = [
			("Lead", "registered"),
			("Document Check", "audit_pending"),
			("Document Upload", "docs_received"),
			("Payment", "payment_pending"),
			("Application Preparation", "in_preparation"),
			("Final Submission", "submitted"),
			("Delivery", "closed"),
		]
		pipeline_overview = []
		now_ts = timezone.now()
		breach_hours_threshold = 72
		for label, stage_key in pipeline_stage_labels:
			stage_apps = Application.objects.filter(current_stage=stage_key).only("created_at")
			open_cases = stage_apps.count()
			total_stage_hours = 0.0
			breached_count = 0
			for app in stage_apps:
				age_hours = max((now_ts - app.created_at).total_seconds() / 3600, 0)
				total_stage_hours += age_hours
				if age_hours >= breach_hours_threshold:
					breached_count += 1

			avg_stage_hours = (total_stage_hours / open_cases) if open_cases else 0
			avg_hours_int = int(avg_stage_hours)
			avg_minutes_int = int((avg_stage_hours - avg_hours_int) * 60)
			pipeline_overview.append(
				{
					"stage": label,
					"openCases": open_cases,
					"avgAge": f"{avg_hours_int}h {avg_minutes_int:02d}m",
					"breached": breached_count,
				}
			)

		refunded_total = Order.objects.filter(order_status="refunded").aggregate(total=Sum("final_amount"))["total"] or Decimal("0")
		audits_requested = AuditReport.objects.count()
		audits_passed = AuditReport.objects.filter(overall_status="pass").count()
		audit_success_ratio = round((audits_passed / audits_requested) * 100, 1) if audits_requested else 0

		completed_apps = Application.objects.filter(completion_date__isnull=False, application_date__isnull=False).only("application_date", "completion_date")
		total_hours = 0.0
		completed_count = 0
		for app in completed_apps:
			duration_hours = (app.completion_date - app.application_date).total_seconds() / 3600
			if duration_hours >= 0:
				total_hours += duration_hours
				completed_count += 1
		avg_processing_time = round(total_hours / completed_count, 1) if completed_count else 0

		csat = TeamPerformance.objects.aggregate(avg=Avg("customer_satisfaction_rating"))["avg"]
		customer_satisfaction = round(float(csat), 1) if csat is not None else 0

		failed_logins = StaffLoginAttempt.objects.filter(success=False, timestamp__date=today).count() if is_admin_viewer else 0
		recent_access_logs = (
			StaffAuditLog.objects.select_related("staff_user").order_by("-timestamp")[:5]
			if is_admin_viewer
			else []
		)
		access_logs = [
			{
				"staff": log.staff_user.full_name if log.staff_user else "System",
				"file": log.target or log.action,
				"time": timezone.localtime(log.timestamp).strftime("%I:%M %p"),
			}
			for log in recent_access_logs
		]

		staff_rows = (
			StaffUser.objects.filter(is_active=True)
			.exclude(access_scope="easyfly_only")
			.exclude(role="admin")
			.order_by("full_name")
		)

		period_key, window_start, window_days, period_label = resolve_team_period(
			request.query_params.get("team_period")
		)
		staff_revenue_start = window_start
		staff_revenue_end = None
		team_from = str(request.query_params.get("team_from") or "").strip()
		team_to = str(request.query_params.get("team_to") or "").strip()
		if team_from or team_to:
			try:
				if team_from:
					staff_revenue_start = timezone.make_aware(datetime.strptime(team_from, "%Y-%m-%d"))
				if team_to:
					staff_revenue_end = timezone.make_aware(datetime.strptime(team_to, "%Y-%m-%d").replace(hour=23, minute=59, second=59, microsecond=999999))
				period_key = "custom"
				window_days = None
				period_label = "Custom dates"
			except ValueError:
				return api_error("Invalid team revenue date range.", error_code="VALIDATION_ERROR")
		staff_revenue_by_id, staff_revenue_summary = calculate_staff_revenue_metrics(
			window_days=window_days,
			window_start=staff_revenue_start,
			window_end=staff_revenue_end,
			service_name=str(request.query_params.get("team_service") or "").strip() or None,
		)
		staff_members = build_staff_team_performance(
			staff_rows,
			window_start=window_start,
			revenue_by_id=staff_revenue_by_id,
		)
		team_performance_meta = {
			"period": period_key,
			"label": period_label,
			"window_days": window_days,
		}


		top_service = service_revenue_breakdown[0]["name"] if service_revenue_breakdown else "N/A"
		order_revenue_total = paid_orders.aggregate(total=Sum("final_amount"))["total"] or Decimal("0")
		full_revenue_total = sum(_full_payment_amount_major(app) for app in full_paid_non_evisa_apps)
		total_realized_revenue = order_revenue_total + full_revenue_total + audit_revenue_total
		service_fee_total = paid_orders.aggregate(total=Sum("service_fee"))["total"] or Decimal("0")
		profitability_pct = round((float(service_fee_total) / float(total_realized_revenue)) * 100, 1) if total_realized_revenue else 0
		cost_per_acquisition = round((float(total_realized_revenue) / converted_leads), 2) if converted_leads else 0

		payload = {
			"kpi_snapshot": {
				"total_leads": total_leads,
				"todays_leads": todays_leads,
				"converted": converted_leads,
				"conversion": f"{conversion_pct}%",
				"revenue_today": float(revenue_today),
				"order_revenue_today": float(order_revenue_today),
				"audit_revenue_today": float(audit_revenue_today),
				"full_payment_revenue_today": float(full_revenue_today),
				"pending_payments": float(pending_payments),
				"avg_ticket_size": float(avg_ticket_size),
			},
			"daily_revenue": daily_revenue,
			"monthly_revenue": monthly_revenue,
			"service_revenue_breakdown": service_revenue_breakdown,
			"pipeline_overview": pipeline_overview,
			"health_metrics": {
				"total_leads": total_leads,
				"leads_converted": converted_leads,
				"conversion": f"{conversion_pct}%",
				"revenue_per_service": " | ".join([f"{item['name']} ₹{item.get('amount', 0):,.0f}" for item in service_revenue_breakdown]) or "N/A",
				"pending_payments": float(pending_payments),
				"refunds_disputes": float(refunded_total),
				"audits_requested": audits_requested,
				"audit_success_ratio": f"{audit_success_ratio}%",
				"avg_processing_time": f"{avg_processing_time}h",
				"customer_satisfaction": f"{customer_satisfaction} / 5",
			},
			"revenue_insights": [
				{"label": "Profitability tracking", "value": f"{profitability_pct}%", "note": "Margin this month", "icon": "TrendingUp"},
				{"label": "Cost per acquisition", "value": f"₹{cost_per_acquisition:,.0f}", "note": "Revenue per conversion", "icon": "Target"},
				{"label": "Revenue per service", "value": top_service, "note": "Top contributor", "icon": "Workflow"},
			],
			"staff_members": staff_members,
			"team_performance": team_performance_meta,
			"staff_revenue_summary": staff_revenue_summary,
			"failed_logins": failed_logins,
			"access_logs": access_logs,
			"alerts_summary": {
				"open": get_open_alerts_count(),
				"acknowledged": AdminAlert.objects.filter(status="acknowledged").count(),
				"critical": get_critical_alerts_count(),
			},
			"pending_reassign_count": TaskReassignRequest.objects.filter(status="pending").count(),
		}

		staff_dashboard_roles = {"case_processor", "reviewer", "support_agent"}
		if viewer_role in staff_dashboard_roles and getattr(request.user, "id", None):
			my_revenue = calculate_staff_revenue_dashboard(request.user.id, window_days=30)
			payload = {
				"view_mode": "staff",
				"my_revenue": my_revenue,
				"kpi_snapshot": my_revenue["kpi_snapshot"],
				"daily_revenue": my_revenue["daily_revenue"],
				"service_revenue_breakdown": my_revenue["service_revenue_breakdown"],
				"monthly_revenue": [],
				"pipeline_overview": [],
				"health_metrics": {},
				"revenue_insights": [],
				"staff_members": [],
				"staff_revenue_summary": {
					"attribution_note": my_revenue.get("attribution_note", ""),
				},
				"failed_logins": 0,
				"access_logs": [],
				"alerts_summary": payload.get("alerts_summary"),
			}
		else:
			payload["view_mode"] = "admin"

		return api_success("Admin dashboard overview fetched successfully.", payload)




class AdminAlertListAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [StaffRolePermission]
	allowed_staff_roles = ["admin", "ops_manager", "case_processor", "reviewer", "support_agent"]

	def get(self, request):
		_refresh_system_admin_alerts()
		alerts_qs = AdminAlert.objects.filter(status__in=["open", "acknowledged"]).order_by("-last_seen_at")
		visible_alerts = [
			alert for alert in alerts_qs
			if isinstance(request.user, StaffUser) and _can_staff_view_admin_alert(request.user, alert)
		]

		# Allow callers to mark visible alerts as read/acknowledged when fetching.
		mark_read = str(request.GET.get("mark_read") or "").strip().lower() in {"1", "true", "yes"}
		if mark_read and visible_alerts:
			now_ts = timezone.now()
			open_ids = [a.id for a in visible_alerts if a.status == "open"]
			if open_ids:
				AdminAlert.objects.filter(id__in=open_ids, status="open").update(status="acknowledged", acknowledged_at=now_ts, updated_at=now_ts)
				# Audit log: staff acknowledged visible alerts in bulk
				_log_staff_audit_action(
					staff_user=request.user if isinstance(request.user, StaffUser) else None,
					action="admin_alerts_marked_read",
					target=f"alert_ids:{','.join(str(i) for i in open_ids)}",
					ip_address=_get_client_ip(request),
				)
				visible_alerts = [
					alert for alert in AdminAlert.objects.filter(status__in=["open", "acknowledged"]).order_by("-last_seen_at")
					if isinstance(request.user, StaffUser) and _can_staff_view_admin_alert(request.user, alert)
				]
		alerts_data = AdminAlertSerializer(visible_alerts, many=True).data
		notifications = []
		staff_prefs = (
			_get_staff_notification_prefs(request.user)
			if isinstance(request.user, StaffUser)
			else None
		)
		staff_role = getattr(request.user, "role", "") if isinstance(request.user, StaffUser) else ""

		# Show pending staff reassign approvals first in the top bell for admin.
		visible_alerts_for_bell = sorted(
			visible_alerts,
			key=lambda a: (
				0 if (getattr(a, "alert_type", "") or "") in {"task_reassign_pending", "staff_help_needed"} else 1,
				0 if (getattr(a, "status", "") or "") == "open" else 1,
				-(a.last_seen_at.timestamp() if getattr(a, "last_seen_at", None) else 0),
			),
		)

		for alert in visible_alerts_for_bell[:12]:
			if alert.alert_type == "system":
				continue
			mod_key = alert_notification_module(alert.alert_type)
			if mod_key and staff_prefs is not None and not notification_module_enabled(staff_prefs, mod_key, staff_role):
				continue
			if (
				alert.alert_type == "lead_converted"
				and isinstance(getattr(alert, "metadata", {}), dict)
				and getattr(request.user, "username", "")
				and alert.metadata.get("processed_by") == getattr(request.user, "username", "")
			):
				continue
			task_ids_meta = alert.metadata.get("task_ids") if isinstance(alert.metadata, dict) else None
			if task_ids_meta and staff_prefs is not None and not notification_module_enabled(staff_prefs, "tasks", staff_role):
				continue
			meta = alert.metadata if isinstance(alert.metadata, dict) else {}
			actor_name = (
				str(meta.get("staff_name") or meta.get("assigned_staff_name") or meta.get("actor_staff_name") or "").strip()
				or "System"
			)
			message_payload = dict(
				action_type=alert.alert_type,
				metadata=meta if meta else alert.message,
				actor=actor_name,
				reference=alert.source_reference,
				title=alert.title,
				message=alert.message,
			)
			notifications.append(
				dict(
					id=f"alert-{alert.id}",
					type=alert.alert_type,
					type_label=get_alert_type_label(alert.alert_type),
					message=format_notification_message(message_payload),
					timestamp=alert.last_seen_at.isoformat() if alert.last_seen_at else None,
					is_read=alert.status == "acknowledged",
					severity=alert.severity,
					task_ids=alert.metadata.get("task_ids") if isinstance(alert.metadata, dict) else None,
					application_id=alert.metadata.get("application_id") if isinstance(alert.metadata, dict) else None,
					task_id=alert.metadata.get("task_id") if isinstance(alert.metadata, dict) else None,
				)
			)

		if isinstance(request.user, StaffUser) and getattr(request.user, "role", "") == "admin":
			recent_logs = (
				StaffAuditLog.objects.select_related("staff_user")
				.filter(action__in=["login", "login_success", "login_failed", "account_locked"])
				.exclude(staff_user_id=request.user.id)
				.order_by("-timestamp")[:12]
			)
			# ✅ renamed to audit_log to avoid clash with alert loop variable
			for audit_log in recent_logs:
				log_mod = AUDIT_ACTION_TO_NOTIFICATION_MODULE.get(str(audit_log.action or "").strip().lower())
				if log_mod and staff_prefs is not None and not notification_module_enabled(staff_prefs, log_mod, staff_role):
					continue
				actor_name = audit_log.staff_user.full_name if audit_log.staff_user else "System Admin"
				notifications.append({
					"id": f"log-{audit_log.id}",
					"type": audit_log.action,
					"type_label": get_alert_type_label(audit_log.action),
					"message": format_notification_message({
						"action_type": audit_log.action,
						"metadata": audit_log.target,
						"actor": actor_name,
						"reference": "",
					}),
					"timestamp": audit_log.timestamp.isoformat() if audit_log.timestamp else None,
					"is_read": True,
					"severity": "high" if audit_log.action in ["login_failed", "account_locked"] else "low",
					"actor": actor_name,
				})

		notifications.sort(key=lambda item: item["timestamp"] or "", reverse=True)
		notifications = notifications[:20]

		unread_count = sum(1 for n in notifications if str(n.get("id", "")).startswith("alert-") and not n.get("is_read"))

		payload = {
			"alerts": alerts_data,
			"notifications": notifications,
			"summary": {
				"open": sum(1 for item in alerts_data if item.get("status") == "open"),
				"acknowledged": sum(1 for item in alerts_data if item.get("status") == "acknowledged"),
				"critical": sum(
					1 for item in alerts_data
					if item.get("severity") in {"high", "critical", "super_critical"}
				),
				"unread": unread_count,
			},
		}
		return api_success("Admin alerts fetched successfully.", payload)


class AdminLogsAPIView(APIView):
	"""Unified admin logs feed (login attempts, staff audit events, activity logs)."""
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [StaffRolePermission]
	allowed_staff_roles = ["admin", "ops_manager"]
	required_module = "logs"

	def get(self, request):
		search = str(request.query_params.get("search") or "").strip().lower()
		event_type = str(request.query_params.get("event_type") or "all").strip().lower()
		date_from = str(request.query_params.get("date_from") or "").strip()
		date_to = str(request.query_params.get("date_to") or "").strip()
		try:
			limit = min(max(int(request.query_params.get("limit", 200)), 1), 500)
		except (TypeError, ValueError):
			limit = 200
		try:
			offset = max(int(request.query_params.get("offset", 0)), 0)
		except (TypeError, ValueError):
			offset = 0

		def _matches_search(row: dict) -> bool:
			if not search:
				return True
			blob = " ".join(
				[
					str(row.get("event") or ""),
					str(row.get("name") or ""),
					str(row.get("ip_address") or ""),
					str(row.get("website_visit_page") or ""),
					str(row.get("target") or ""),
				]
			).lower()
			return search in blob

		def _normalize_page(value: str) -> str:
			raw = str(value or "").strip()
			if not raw:
				return ""
			# Strip URL scheme+domain when present.
			if "://" in raw:
				try:
					raw = "/" + raw.split("://", 1)[1].split("/", 1)[1]
				except Exception:
					raw = "/"
			# Keep only path segment (exclude query/hash) for cleaner logs table.
			raw = raw.split("?", 1)[0].split("#", 1)[0].strip()
			if raw and not raw.startswith("/"):
				raw = f"/{raw}"
			return raw

		def _extract_page(target: str) -> str:
			target_value = str(target or "").strip()
			if not target_value:
				return ""
			if "page:" in target_value.lower():
				parts = target_value.split("|")
				for part in parts:
					if part.lower().startswith("page:"):
						return _normalize_page(part.split(":", 1)[1].strip())
			if "/" in target_value:
				return _normalize_page(target_value)
			return ""

		log_rows: list[dict] = []

		login_attempts = StaffLoginAttempt.objects.all().order_by("-timestamp")[:600]
		for item in login_attempts:
			row = {
				"id": f"staff-login-{item.id}",
				"record_id": item.id,
				"source": "staff_login_attempt",
				"event_type": "login" if item.success else "failed_attempt",
				"event": "login_success" if item.success else "login_failed",
				"name": item.email or "Unknown",
				"ip_address": item.ip_address or "",
				"website_visit_page": "/admin/login",
				"target": "Admin login",
				"timestamp": item.timestamp.isoformat() if item.timestamp else None,
			}
			log_rows.append(row)

		staff_audit_logs = StaffAuditLog.objects.select_related("staff_user").order_by("-timestamp")[:900]
		for item in staff_audit_logs:
			action = str(item.action or "").strip().lower()
			target = str(item.target or "").strip()
			page = _extract_page(target)
			if action in {"login", "login_success", "logout"}:
				derived_type = "login"
			elif action in {"login_failed", "account_locked", "security_breach"}:
				derived_type = "failed_attempt"
			elif action in {"page_view", "page_visit"} or bool(page):
				derived_type = "website_visit"
			else:
				derived_type = "event"

			row = {
				"id": f"staff-audit-{item.id}",
				"record_id": item.id,
				"source": "staff_audit_log",
				"event_type": derived_type,
				"event": action or "event",
				"name": item.staff_user.full_name if item.staff_user and item.staff_user.full_name else (item.staff_user.username if item.staff_user else "System"),
				"ip_address": item.ip_address or "",
				"website_visit_page": page,
				"target": target,
				"timestamp": item.timestamp.isoformat() if item.timestamp else None,
			}
			log_rows.append(row)

		activity_logs = ActivityLog.objects.select_related("user").order_by("-created_at")[:900]
		for item in activity_logs:
			action_type = str(item.action_type or "").strip().lower()
			entity_type = str(item.entity_type or "").strip().lower()
			change_description = str(item.change_description or "").strip()
			website_page = _normalize_page(change_description) if "/" in change_description else ""
			if action_type in {"login", "logout"}:
				derived_type = "login"
			elif bool(getattr(item, "failed_login_attempt", False)):
				derived_type = "failed_attempt"
			elif action_type == "view":
				derived_type = "website_visit"
			else:
				derived_type = "event"

			row = {
				"id": f"activity-{item.id}",
				"record_id": item.id,
				"source": "activity_log",
				"event_type": derived_type,
				"event": f"{action_type}:{entity_type}" if entity_type else action_type,
				"name": item.user.email if item.user else "System",
				"ip_address": item.ip_address or "",
				"website_visit_page": website_page,
				"target": change_description,
				"timestamp": item.created_at.isoformat() if item.created_at else None,
			}
			log_rows.append(row)

		# KPI summary must remain stable regardless of active filter/search.
		global_summary = {
			"total": len(log_rows),
			"login_count": sum(1 for row in log_rows if row.get("event_type") == "login"),
			"failed_attempt_count": sum(1 for row in log_rows if row.get("event_type") == "failed_attempt"),
			"website_visit_count": sum(1 for row in log_rows if row.get("event_type") == "website_visit"),
			"event_count": sum(1 for row in log_rows if row.get("event_type") == "event"),
		}

		filtered_rows = log_rows
		if event_type in {"login", "failed_attempt", "website_visit", "event"}:
			filtered_rows = [row for row in filtered_rows if row.get("event_type") == event_type]
		if search:
			filtered_rows = [row for row in filtered_rows if _matches_search(row)]
		if date_from or date_to:
			from_day = None
			to_day = None
			try:
				from_day = datetime.fromisoformat(date_from).date() if date_from else None
			except Exception:
				from_day = None
			try:
				to_day = datetime.fromisoformat(date_to).date() if date_to else None
			except Exception:
				to_day = None

			def _in_date_range(row: dict) -> bool:
				ts = row.get("timestamp")
				if not ts:
					return False
				try:
					ts_day = datetime.fromisoformat(str(ts).replace("Z", "+00:00")).date()
				except Exception:
					return False
				if from_day and ts_day < from_day:
					return False
				if to_day and ts_day > to_day:
					return False
				return True

			filtered_rows = [row for row in filtered_rows if _in_date_range(row)]

		filtered_rows.sort(key=lambda row: row.get("timestamp") or "", reverse=True)
		total_count = len(filtered_rows)
		paginated = filtered_rows[offset:offset + limit]

		from core.services.ip_security_service import serialize_ip_security_payload

		return api_success(
			"Admin logs fetched successfully.",
			{
				"results": paginated,
				"summary": global_summary,
				"pagination": {
					"limit": limit,
					"offset": offset,
					"total": total_count,
					"has_more": offset + limit < total_count,
				},
				"ip_security": serialize_ip_security_payload(),
			},
		)

	def delete(self, request):
		items = request.data.get("items", [])
		if not isinstance(items, list) or not items:
			return api_error(
				"Provide items as a non-empty list.",
				error_code="VALIDATION_ERROR",
				http_status=status.HTTP_400_BAD_REQUEST,
			)

		login_ids: list[int] = []
		audit_ids: list[int] = []
		activity_ids: list[int] = []

		for row in items:
			if not isinstance(row, dict):
				continue
			source = str(row.get("source") or "").strip()
			record_id = row.get("record_id")
			try:
				record_id_int = int(record_id)
			except (TypeError, ValueError):
				continue
			if record_id_int <= 0:
				continue
			if source == "staff_login_attempt":
				login_ids.append(record_id_int)
			elif source == "staff_audit_log":
				audit_ids.append(record_id_int)
			elif source == "activity_log":
				activity_ids.append(record_id_int)

		if not login_ids and not audit_ids and not activity_ids:
			return api_error(
				"No valid log rows selected.",
				error_code="VALIDATION_ERROR",
				http_status=status.HTTP_400_BAD_REQUEST,
			)

		deleted = {
			"staff_login_attempt": 0,
			"staff_audit_log": 0,
			"activity_log": 0,
		}

		with transaction.atomic():
			if login_ids:
				deleted["staff_login_attempt"], _ = StaffLoginAttempt.objects.filter(id__in=login_ids).delete()
			if audit_ids:
				deleted["staff_audit_log"], _ = StaffAuditLog.objects.filter(id__in=audit_ids).delete()
			if activity_ids:
				deleted["activity_log"], _ = ActivityLog.objects.filter(id__in=activity_ids).delete()

		total_deleted = sum(deleted.values())
		_log_staff_audit_action(
			staff_user=request.user if isinstance(request.user, StaffUser) else None,
			action="admin_logs_deleted",
			target=f"total:{total_deleted}|login:{deleted['staff_login_attempt']}|audit:{deleted['staff_audit_log']}|activity:{deleted['activity_log']}",
			ip_address=_get_client_ip(request),
		)

		return api_success(
			"Selected logs deleted successfully.",
			{
				"deleted": deleted,
				"total_deleted": total_deleted,
			},
		)


class PageVisitLogAPIView(APIView):
	"""Capture customer/public website page visits for central logs."""
	permission_classes = [permissions.AllowAny]
	authentication_classes = []

	def post(self, request):
		page_raw = str(request.data.get("page") or "").strip()
		if not page_raw:
			return api_error("page is required.", error_code="VALIDATION_ERROR")

		page = page_raw.split("?", 1)[0].split("#", 1)[0].strip()
		if page and not page.startswith("/"):
			page = f"/{page}"
		if not page:
			return api_error("Invalid page path.", error_code="VALIDATION_ERROR")

		user_obj = None
		try:
			if getattr(request, "user", None) and getattr(request.user, "is_authenticated", False):
				user_obj = get_or_create_core_user(request.user)
		except Exception:
			user_obj = None

		ip_address = _get_client_ip(request)
		ActivityLog.objects.create(
			user=user_obj,
			action_type="view",
			entity_type="application",
			entity_id=None,
			change_description=page,
			ip_address=ip_address,
		)
		from core.services.ip_security_service import evaluate_ip_after_request

		evaluate_ip_after_request(ip_address)
		return api_success("Page visit logged.", {"page": page})


class AdminIpSecurityAPIView(APIView):
	"""IP threshold settings and block list management."""
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [StaffRolePermission]
	allowed_staff_roles = ["admin", "ops_manager"]
	required_module = "settings"

	def patch(self, request):
		from core.services.ip_security_service import get_ip_security_settings, serialize_ip_security_payload

		config = get_ip_security_settings()
		threshold = request.data.get("daily_request_threshold")
		alerts_enabled = request.data.get("alerts_enabled")

		update_fields = ["updated_at"]
		if threshold is not None:
			try:
				threshold_int = int(threshold)
			except (TypeError, ValueError):
				return api_error("daily_request_threshold must be a number.", error_code="VALIDATION_ERROR")
			if threshold_int < 1 or threshold_int > 10000:
				return api_error("daily_request_threshold must be between 1 and 10000.", error_code="VALIDATION_ERROR")
			config.daily_request_threshold = threshold_int
			update_fields.append("daily_request_threshold")
		if alerts_enabled is not None:
			config.alerts_enabled = bool(alerts_enabled)
			update_fields.append("alerts_enabled")

		if len(update_fields) > 1:
			config.save(update_fields=update_fields)

		_log_staff_audit_action(
			staff_user=request.user if isinstance(request.user, StaffUser) else None,
			action="ip_security_settings_updated",
			target=f"threshold:{config.daily_request_threshold}|alerts:{config.alerts_enabled}",
			ip_address=_get_client_ip(request),
		)
		return api_success("IP security settings updated.", serialize_ip_security_payload())

	def post(self, request):
		from core.services.ip_security_service import (
			block_ip_address,
			serialize_ip_security_payload,
			unblock_ip_address,
		)

		action = str(request.data.get("action") or "").strip().lower()
		ip_address = str(request.data.get("ip_address") or "").strip()
		reason = str(request.data.get("reason") or "").strip()

		if not ip_address:
			return api_error("ip_address is required.", error_code="VALIDATION_ERROR")

		if action == "block":
			block_ip_address(
				ip_address=ip_address,
				reason=reason,
				blocked_by=request.user if isinstance(request.user, StaffUser) else None,
			)
			_upsert_admin_alert(
				key=f"ip-blocked:{ip_address}",
				alert_type="security",
				severity="high",
				title=f"IP blocked by admin — {ip_address}",
				message=reason or f"IP {ip_address} was blocked from accessing the site.",
				source_reference=ip_address,
				metadata={"ip_address": ip_address, "blocked": True},
			)
			_log_staff_audit_action(
				staff_user=request.user if isinstance(request.user, StaffUser) else None,
				action="ip_blocked",
				target=ip_address,
				ip_address=_get_client_ip(request),
			)
		elif action == "unblock":
			if not unblock_ip_address(ip_address=ip_address):
				return api_error("IP is not currently blocked.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
			_log_staff_audit_action(
				staff_user=request.user if isinstance(request.user, StaffUser) else None,
				action="ip_unblocked",
				target=ip_address,
				ip_address=_get_client_ip(request),
			)
		else:
			return api_error("action must be 'block' or 'unblock'.", error_code="VALIDATION_ERROR")

		return api_success(f"IP {action} completed.", serialize_ip_security_payload())


class PublicIpStatusAPIView(APIView):
	"""Public check used by frontend middleware to deny blocked visitors."""
	permission_classes = [permissions.AllowAny]
	authentication_classes = []

	def get(self, request):
		from core.services.ip_security_service import is_ip_blocked

		ip_address = _get_client_ip(request)
		return api_success(
			"IP status fetched.",
			{"ip_address": ip_address, "blocked": is_ip_blocked(ip_address)},
		)


class AdminAlertStatusAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [StaffRolePermission]
	allowed_staff_roles = ["admin", "ops_manager", "case_processor", "reviewer", "support_agent"]

	def patch(self, request, alert_id: int):
		alert = AdminAlert.objects.filter(id=alert_id).first()
		if not alert:
			return api_error("Alert not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		if not isinstance(request.user, StaffUser) or not _can_staff_view_admin_alert(request.user, alert):
			return api_error(
				"You are not allowed to update this alert.",
				error_code="FORBIDDEN",
				http_status=status.HTTP_403_FORBIDDEN,
			)

		serializer = AdminAlertStatusUpdateSerializer(data=request.data)
		if not serializer.is_valid():
			return api_error(serializer.errors, error_code="VALIDATION_ERROR")

		now_ts = timezone.now()
		next_status = serializer.validated_data["status"]
		alert.status = next_status
		update_fields = ["status", "updated_at"]

		if next_status == "acknowledged":
			alert.acknowledged_at = now_ts
			update_fields.append("acknowledged_at")
		if next_status in {"resolved", "dismissed"}:
			alert.resolved_at = now_ts
			alert.resolved_by = request.user if isinstance(request.user, StaffUser) else None
			update_fields.extend(["resolved_at", "resolved_by"])

		alert.save(update_fields=update_fields)
		_log_staff_audit_action(
			staff_user=request.user if isinstance(request.user, StaffUser) else None,
			action="admin_alert_status_updated",
			target=f"alert_id:{alert.id}|status:{next_status}",
			ip_address=_get_client_ip(request),
		)

		return api_success("Alert status updated.", AdminAlertSerializer(alert).data)


class EasyFlyBookingListAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [StaffRolePermission]
	allowed_staff_roles = ["admin", "ops_manager", "case_processor", "reviewer", "support_agent"]
	parser_classes = [JSONParser, FormParser, MultiPartParser]

	def get(self, request):
		from core.easyfly.utils.booking_visibility import build_permissions, get_bookings_for_user

		bookings = EasyFlyBooking.objects.all().order_by("-dep_date", "-created_at")

		search = str(request.GET.get("search") or "").strip().lower()
		supplier = str(request.GET.get("supplier") or "").strip().lower()
		airline = str(request.GET.get("airline") or "").strip().lower()
		dep_from = str(request.GET.get("dep_from") or "").strip()
		dep_to = str(request.GET.get("dep_to") or "").strip()
		booked_from = str(request.GET.get("booked_from") or "").strip()
		booked_to = str(request.GET.get("booked_to") or "").strip()
		schedule_change = str(request.GET.get("schedule_change") or "").strip().lower()
		created_by = str(request.GET.get("created_by") or "").strip()

		if search:
			bookings = bookings.filter(
				Q(sr_no__icontains=search)
				| Q(supplier__icontains=search)
				| Q(invoice_number__icontains=search)
				| Q(pnr__icontains=search)
				| Q(pax_name__icontains=search)
			)
		if supplier and supplier != "all":
			bookings = bookings.filter(supplier__iexact=supplier)
		if airline and airline != "all":
			bookings = bookings.filter(airline_code__iexact=airline)
		if schedule_change and schedule_change != "all":
			bookings = bookings.filter(schedule_change=schedule_change)
		if dep_from:
			bookings = bookings.filter(dep_date__gte=dep_from)
		if dep_to:
			bookings = bookings.filter(dep_date__lte=dep_to)
		if booked_from:
			bookings = bookings.filter(created_at__date__gte=booked_from)
		if booked_to:
			bookings = bookings.filter(created_at__date__lte=booked_to)
		if created_by.isdigit():
			bookings = bookings.filter(created_by_staff_id=int(created_by))

		bookings = get_bookings_for_user(request.user, bookings)

		return api_success(
			"EasyFly bookings fetched successfully.",
			{
				"bookings": EasyFlyBookingSerializer(bookings, many=True).data,
				"total": bookings.count(),
				"permissions": build_permissions(request.user),
			},
		)

	def post(self, request):
		from core.easyfly.utils.booking_visibility import READ_ONLY_ROLES

		role = getattr(request.user, "role", "")
		if role in READ_ONLY_ROLES:
			return api_error(
				"Your role does not allow creating bookings.",
				error_code="FORBIDDEN",
				http_status=status.HTTP_403_FORBIDDEN,
			)

		if not isinstance(request.user, StaffUser):
			return api_error("You are not allowed to create bookings.", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

		serializer = EasyFlyBookingSerializer(data=request.data)
		if not serializer.is_valid():
			return api_error(serializer.errors, error_code="VALIDATION_ERROR")

		booking = serializer.save(created_by_staff_id=request.user.id)
		return api_success("EasyFly booking created successfully.", EasyFlyBookingSerializer(booking).data, http_status=status.HTTP_201_CREATED)


class EasyFlyBookingPaymentCreateOrderAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [StaffRolePermission]
	allowed_staff_roles = ["admin", "ops_manager", "case_processor", "reviewer", "support_agent"]
	parser_classes = [JSONParser, FormParser, MultiPartParser]

	def get_object(self, booking_id: int) -> EasyFlyBooking | None:
		return EasyFlyBooking.objects.filter(id=booking_id).first()

	def post(self, request, booking_id: int):
		booking = self.get_object(booking_id)
		if not booking:
			return api_error("EasyFly booking not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		if isinstance(request.user, StaffUser) and getattr(request.user, "role", "") != "admin" and booking.created_by_staff_id not in {None, request.user.id}:
			return api_error("You are not allowed to update this booking.", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

		currency = _audit_currency()
		amount_minor = to_minor_units(max(int(booking.amount_due or 0), 0), currency)
		if amount_minor <= 0:
			return api_error("No pending amount is available for payment.", error_code="NO_PAYMENT_DUE", http_status=status.HTTP_400_BAD_REQUEST)

		success_url, cancel_url = build_stripe_return_urls(
			f"/admin/easyfly/{booking.id}",
			reference_number=booking.sr_no or str(booking.id),
			extra_query={"payment_kind": "easyfly"},
		)
		try:
			order = create_stripe_checkout_session(
				amount_minor=amount_minor,
				currency=currency,
				product_name=f"EasyFly booking - {booking.sr_no}",
				metadata={
					"reference_number": booking.sr_no or str(booking.id),
					"purpose": "easyfly_booking_payment",
					"booking_id": str(booking.id),
				},
				success_url=success_url,
				cancel_url=cancel_url,
			)
		except Exception as exc:
			return api_error(str(exc), error_code="PAYMENT_GATEWAY_ERROR", http_status=status.HTTP_502_BAD_GATEWAY)

		booking.razorpay_order_id = str(order.get("id") or "")
		booking.payment_status = "created"
		booking.save(update_fields=["razorpay_order_id", "payment_status", "updated_at"])

		return api_success(
			"Stripe checkout session created.",
			{
				"booking_id": booking.id,
				"stripe_publishable_key": settings.STRIPE_PUBLISHABLE_KEY,
				"stripe_session_id": order.get("id"),
				"checkout_url": order.get("url"),
				"amount": order.get("amount", amount_minor),
				"currency": order.get("currency", currency),
				"name": "FlyOCI EasyFly",
				"description": f"EasyFly booking payment - {booking.sr_no}",
			},
			http_status=status.HTTP_201_CREATED,
		)


class EasyFlyBookingPaymentConfirmAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [StaffRolePermission]
	allowed_staff_roles = ["admin", "ops_manager", "case_processor", "reviewer", "support_agent"]
	parser_classes = [JSONParser, FormParser, MultiPartParser]

	def get_object(self, booking_id: int) -> EasyFlyBooking | None:
		return EasyFlyBooking.objects.filter(id=booking_id).first()

	@transaction.atomic
	def post(self, request, booking_id: int):
		booking = self.get_object(booking_id)
		if not booking:
			return api_error("EasyFly booking not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		if isinstance(request.user, StaffUser) and getattr(request.user, "role", "") != "admin" and booking.created_by_staff_id not in {None, request.user.id}:
			return api_error("You are not allowed to update this booking.", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

		session_id = str(
			request.data.get("stripe_session_id")
			or request.data.get("razorpay_order_id")
			or request.data.get("order_id")
			or ""
		).strip()

		if not session_id:
			return api_error("stripe_session_id is required.", error_code="VALIDATION_ERROR")

		try:
			payment_data = verify_stripe_checkout_session(
				session_id,
				expected_reference=booking.sr_no or str(booking.id),
				expected_purpose="easyfly_booking_payment",
			)
		except ValueError:
			booking.payment_status = "failed"
			booking.save(update_fields=["payment_status", "updated_at"])
			return api_error("Stripe payment verification failed.", error_code="PAYMENT_VERIFICATION_FAILED", http_status=status.HTTP_400_BAD_REQUEST)

		booking.razorpay_order_id = session_id
		booking.razorpay_payment_id = payment_data["payment_id"]
		booking.razorpay_signature = "stripe"
		booking.payment_status = "paid"
		booking.amount_received = max(int(booking.amount_received or 0), int(booking.pay_agreed or booking.amount_paid or 0))
		booking.amount_due = max(0, int(booking.pay_agreed or 0) - int(booking.amount_received or 0))
		booking.save(update_fields=["razorpay_order_id", "razorpay_payment_id", "razorpay_signature", "payment_status", "amount_received", "amount_due", "updated_at"])

		return api_success("EasyFly payment confirmed.", EasyFlyBookingSerializer(booking, context={"request": request}).data, http_status=status.HTTP_200_OK)


class EasyFlyBookingDetailAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [StaffRolePermission]
	allowed_staff_roles = ["admin", "ops_manager", "case_processor", "reviewer", "support_agent"]
	parser_classes = [JSONParser, FormParser, MultiPartParser]
	ATTACHMENT_NAME_FIELDS = {
		"invoice_file": "invoice_file",
		"atol_file": "atol_file",
		"passport_file": "passport_file",
		"age_screenshot_file": "age_screenshot_file",
		"payment_screenshot_file": "payment_screenshot_file",
		"receipt_file": "receipt_file",
		"transfer_screenshot_file": "transfer_screenshot_file",
		"ticket_file": "ticket_file",
	}

	def get_object(self, booking_id: int) -> EasyFlyBooking | None:
		return (
			EasyFlyBooking.objects.prefetch_related("payment_ledger", "passengers")
			.filter(id=booking_id)
			.first()
		)

	@staticmethod
	def _parse_passengers_payload(raw) -> list | None:
		import json

		if raw is None:
			return None
		if isinstance(raw, str):
			raw = raw.strip()
			if not raw:
				return []
			try:
				raw = json.loads(raw)
			except json.JSONDecodeError:
				return None
		if isinstance(raw, list):
			return raw
		return None

	@staticmethod
	def _sync_passengers(booking: EasyFlyBooking, passengers_data: list) -> None:
		keep_ids: list[int] = []
		for row in passengers_data:
			if not isinstance(row, dict):
				continue
			passenger_id = row.get("id")
			payload = {
				"passenger_type": row.get("passenger_type") or row.get("type") or "adult",
				"first_name": (row.get("first_name") or row.get("firstName") or "").strip(),
				"last_name": (row.get("last_name") or row.get("lastName") or "").strip(),
				"dob": row.get("dob") or None,
				"passport_expiry": row.get("passport_expiry") or row.get("passportExpiry") or None,
			}
			if payload["dob"] == "":
				payload["dob"] = None
			if payload["passport_expiry"] == "":
				payload["passport_expiry"] = None
			if payload["passenger_type"] not in {"adult", "youth", "child", "infant"}:
				payload["passenger_type"] = "adult"

			passenger = None
			if passenger_id not in (None, "", "null"):
				try:
					passenger = booking.passengers.filter(id=int(passenger_id)).first()
				except (TypeError, ValueError):
					passenger = None

			if passenger:
				for key, value in payload.items():
					setattr(passenger, key, value)
				passenger.save()
			else:
				passenger = EasyFlyPassenger.objects.create(booking=booking, **payload)
			keep_ids.append(passenger.id)

		booking.passengers.exclude(id__in=keep_ids).delete()

	def get(self, request, booking_id: int):
		booking = self.get_object(booking_id)
		if not booking:
			return api_error("EasyFly booking not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		if isinstance(request.user, StaffUser) and getattr(request.user, "role", "") != "admin" and booking.created_by_staff_id not in {None, request.user.id}:
			return api_error("You are not allowed to view this booking.", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)
		return api_success("EasyFly booking fetched successfully.", EasyFlyBookingSerializer(booking, context={"request": request}).data)

	def patch(self, request, booking_id: int):
		booking = self.get_object(booking_id)
		if not booking:
			return api_error("EasyFly booking not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		if isinstance(request.user, StaffUser) and getattr(request.user, "role", "") != "admin" and booking.created_by_staff_id not in {None, request.user.id}:
			return api_error("You are not allowed to update this booking.", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

		serializer = EasyFlyBookingSerializer(booking, data=request.data, partial=True)
		if not serializer.is_valid():
			return api_error(serializer.errors, error_code="VALIDATION_ERROR")
		serializer.save()

		passengers_raw = request.data.get("passengers")
		passengers_data = self._parse_passengers_payload(passengers_raw)
		if passengers_data is not None:
			self._sync_passengers(booking, passengers_data)

		passenger_id_raw = request.data.get("passenger_id")
		passenger_passport = request.FILES.get("passenger_passport_file") or (
			request.FILES.get("passport_file") if passenger_id_raw not in (None, "") else None
		)
		if passenger_id_raw not in (None, "") and passenger_passport:
			try:
				passenger = booking.passengers.filter(id=int(passenger_id_raw)).first()
			except (TypeError, ValueError):
				passenger = None
			if passenger:
				passenger.passport_file = passenger_passport
				passenger.save(update_fields=["passport_file"])
				# Keep booking-level passport flag in sync for list docs badges.
				booking.docs_passport = True
				booking.passport_file = passenger_passport
				booking.save(update_fields=["docs_passport", "passport_file", "updated_at"])

		if request.FILES:
			attachment_name_tokens = dict(getattr(booking, "attachment_name_tokens", {}) or {})
			for file_field, token_field in self.ATTACHMENT_NAME_FIELDS.items():
				uploaded_file = request.FILES.get(file_field)
				if uploaded_file:
					attachment_name_tokens[token_field] = encrypt_text_aes256((getattr(uploaded_file, "name", "") or "").strip())
			booking.attachment_name_tokens = attachment_name_tokens
			booking.save(update_fields=["attachment_name_tokens", "updated_at"])

		booking.refresh_from_db()
		booking = self.get_object(booking_id) or booking
		return api_success("EasyFly booking updated successfully.", EasyFlyBookingSerializer(booking, context={"request": request}).data)

	def put(self, request, booking_id: int):
		return self.patch(request, booking_id)

	def delete(self, request, booking_id: int):
		booking = self.get_object(booking_id)
		if not booking:
			return api_error("EasyFly booking not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		if isinstance(request.user, StaffUser) and getattr(request.user, "role", "") != "admin" and booking.created_by_staff_id not in {None, request.user.id}:
			return api_error("You are not allowed to delete this booking.", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

		booking.delete()
		return api_success("EasyFly booking deleted successfully.", {"booking_id": booking_id})


class EasyFlyAIVerifyAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [StaffRolePermission]
	allowed_staff_roles = ["admin", "ops_manager", "case_processor", "reviewer", "support_agent"]

	def post(self, request, booking_id):
		booking = EasyFlyBooking.objects.filter(id=booking_id).first()
		if not booking:
			return api_error("Booking not found.", error_code="NOT_FOUND", http_status=404)

		passengers = list(booking.passengers.all())
		checks = []
		risk = "green"

		# Check 1 — ticket uploaded
		ticket_uploaded = bool(booking.ticket_file)
		checks.append({
			"check": "Ticket uploaded",
			"result": "pass" if ticket_uploaded else "fail",
		})
		if not ticket_uploaded:
			risk = "red"

		# Check 2 — passport uploaded for all passengers
		if passengers:
			all_passports = all(bool(p.passport_file) for p in passengers)
			checks.append({
				"check": "Passport uploaded for all passengers",
				"result": "pass" if all_passports else "fail",
			})
			if not all_passports:
				risk = "red"
		else:
			checks.append({
				"check": "Passport uploaded for all passengers",
				"result": "fail",
			})
			risk = "red"

		# Check 3 — DOB present for children and infants
		if passengers:
			dob_ok = all(
				p.dob is not None
				for p in passengers
				if p.passenger_type in ("child", "infant")
			)
			checks.append({
				"check": "DOB present for children/infants",
				"result": "pass" if dob_ok else "fail",
			})
			if not dob_ok:
				risk = "red"

		# Check 4 — passport expiry valid for travel date
		expiry_ok = True
		for p in passengers:
			if p.passport_expiry and p.passport_expiry < booking.dep_date:
				expiry_ok = False
				break
		checks.append({
			"check": "Passport expiry valid for travel",
			"result": "pass" if expiry_ok else "warning",
		})
		if not expiry_ok and risk == "green":
			risk = "amber"

		# Check 5 — passenger names complete
		if passengers:
			names_ok = all(
				p.first_name.strip() and p.last_name.strip()
				for p in passengers
			)
			checks.append({
				"check": "Passenger names complete",
				"result": "pass" if names_ok else "fail",
			})
			if not names_ok:
				risk = "red"

		# Check 6 — no passengers added at all
		if not passengers:
			risk = "red"
			checks = [{"check": "No passengers added to booking", "result": "fail"}]

		return api_success("AI verification complete.", {
			"risk_score": risk,
			"checks": checks,
		})


class EasyFlyExtractTicketAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [StaffRolePermission]
	allowed_staff_roles = ["admin", "ops_manager", "case_processor", "reviewer", "support_agent"]
	parser_classes = [JSONParser, FormParser, MultiPartParser]

	def post(self, request):
		uploaded = request.FILES.get("file") or request.FILES.get("ticket_file")
		if not uploaded:
			return api_error("No ticket file uploaded.", error_code="VALIDATION_ERROR")

		file_bytes = b"".join(chunk for chunk in uploaded.chunks())
		try:
			from core.easyfly.ticket_extraction import extract_ticket_from_bytes

			parsed = extract_ticket_from_bytes(file_bytes, getattr(uploaded, "name", "") or "")
		except ValueError as exc:
			return api_error(str(exc), error_code="EXTRACTION_FAILED")
		except Exception:
			logger.exception("EasyFly ticket extraction failed")
			return api_error(
				"Could not extract ticket details. Please fill fields manually.",
				error_code="EXTRACTION_FAILED",
			)

		return api_success("Ticket details extracted.", parsed)


class EasyFlyPaymentLedgerListAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [StaffRolePermission]
	allowed_staff_roles = ["admin", "ops_manager", "case_processor", "reviewer", "support_agent"]
	parser_classes = [JSONParser, FormParser, MultiPartParser]

	def get_booking(self, booking_id):
		return EasyFlyBooking.objects.filter(id=booking_id).first()

	def get(self, request, booking_id):
		booking = self.get_booking(booking_id)
		if not booking:
			return api_error("Booking not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		entries = booking.payment_ledger.all()
		return api_success(
			"Payment ledger fetched.",
			EasyFlyPaymentLedgerSerializer(entries, many=True, context={"request": request}).data,
		)

	def post(self, request, booking_id):
		booking = self.get_booking(booking_id)
		if not booking:
			return api_error("Booking not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		data = request.data.copy()
		data["booking"] = booking_id

		if isinstance(request.user, StaffUser):
			data["entered_by"] = getattr(request.user, "full_name", "") or getattr(request.user, "username", "")
			data["entered_by_staff_id"] = request.user.id

		if "proof_file" in request.FILES:
			data["proof_file"] = request.FILES["proof_file"]

		serializer = EasyFlyPaymentLedgerSerializer(data=data, context={"request": request})
		if not serializer.is_valid():
			return api_error(serializer.errors, error_code="VALIDATION_ERROR")
		entry = serializer.save()

		if "proof_file" in request.FILES:
			tokens = dict(entry.attachment_name_tokens or {})
			tokens["proof_file"] = encrypt_text_aes256((request.FILES["proof_file"].name or "").strip())
			entry.attachment_name_tokens = tokens
			entry.save(update_fields=["attachment_name_tokens", "updated_at"])
			entry.refresh_from_db()

		return api_success(
			"Payment entry created.",
			EasyFlyPaymentLedgerSerializer(entry, context={"request": request}).data,
			http_status=status.HTTP_201_CREATED,
		)


class EasyFlyPaymentLedgerDetailAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [StaffRolePermission]
	allowed_staff_roles = ["admin", "ops_manager", "case_processor", "reviewer", "support_agent"]
	parser_classes = [JSONParser, FormParser, MultiPartParser]

	def get_object(self, booking_id, entry_id):
		return EasyFlyPaymentLedger.objects.filter(id=entry_id, booking_id=booking_id).first()

	def patch(self, request, booking_id, entry_id):
		entry = self.get_object(booking_id, entry_id)
		if not entry:
			return api_error("Payment entry not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		verified_fields = []
		if "status" in request.data and request.data["status"] == "verified":
			if not isinstance(request.user, StaffUser) or getattr(request.user, "role", "") != "admin":
				return api_error(
					"Only admin can verify payments.",
					error_code="FORBIDDEN",
					http_status=status.HTTP_403_FORBIDDEN,
				)
			entry.verified_by = getattr(request.user, "full_name", "") or getattr(request.user, "username", "")
			entry.verified_by_staff_id = request.user.id
			entry.verified_at = timezone.now()
			verified_fields = ["verified_by", "verified_by_staff_id", "verified_at"]

		patch_data = request.data.copy()
		if "proof_file" in request.FILES:
			patch_data["proof_file"] = request.FILES["proof_file"]

		serializer = EasyFlyPaymentLedgerSerializer(entry, data=patch_data, partial=True, context={"request": request})
		if not serializer.is_valid():
			return api_error(serializer.errors, error_code="VALIDATION_ERROR")
		entry = serializer.save()

		if verified_fields:
			entry.save(update_fields=[*verified_fields, "status", "updated_at"])

		if "proof_file" in request.FILES:
			tokens = dict(entry.attachment_name_tokens or {})
			tokens["proof_file"] = encrypt_text_aes256((request.FILES["proof_file"].name or "").strip())
			entry.attachment_name_tokens = tokens
			entry.save(update_fields=["attachment_name_tokens", "updated_at"])
			entry.refresh_from_db()

		return api_success(
			"Payment entry updated.",
			EasyFlyPaymentLedgerSerializer(entry, context={"request": request}).data,
		)

	def delete(self, request, booking_id, entry_id):
		entry = self.get_object(booking_id, entry_id)
		if not entry:
			return api_error("Payment entry not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		if entry.status == "verified" and getattr(request.user, "role", "") != "admin":
			return api_error(
				"Cannot delete a verified payment entry.",
				error_code="FORBIDDEN",
				http_status=status.HTTP_403_FORBIDDEN,
			)

		entry.delete()
		return api_success("Payment entry deleted.", {"entry_id": entry_id})


class EasyFlyStaffRevenueEntryListAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [StaffRolePermission]
	allowed_staff_roles = ["admin", "ops_manager", "case_processor", "reviewer", "support_agent"]
	parser_classes = [JSONParser, FormParser, MultiPartParser]

	ADMIN_ROLES = {"admin", "ops_manager"}
	STAFF_ENTRY_ROLES = {"case_processor", "support_agent", "reviewer"}

	def get(self, request):
		role = getattr(request.user, "role", "")
		if role not in self.ADMIN_ROLES:
			return api_error(
				"Revenue history is only available to admin.",
				error_code="FORBIDDEN",
				http_status=status.HTTP_403_FORBIDDEN,
			)

		qs = EasyFlyStaffRevenueEntry.objects.all()
		status_filter = (request.query_params.get("status") or "").strip()
		entry_date = (request.query_params.get("entry_date") or "").strip()
		if status_filter:
			qs = qs.filter(status=status_filter)
		if entry_date:
			qs = qs.filter(entry_date=entry_date)

		return api_success(
			"Staff revenue entries fetched.",
			EasyFlyStaffRevenueEntrySerializer(qs, many=True, context={"request": request}).data,
		)

	def post(self, request):
		role = getattr(request.user, "role", "")
		is_admin = role in self.ADMIN_ROLES
		if role not in self.STAFF_ENTRY_ROLES and not is_admin:
			return api_error(
				"Only staff or admin can submit revenue entries.",
				error_code="FORBIDDEN",
				http_status=status.HTTP_403_FORBIDDEN,
			)

		data = request.data.copy()
		data.pop("entry_date", None)
		data.pop("status", None)
		data.pop("entered_by", None)
		data.pop("entered_by_staff_id", None)
		data.pop("reviewed_by", None)
		data.pop("reviewed_by_staff_id", None)
		data.pop("reviewed_at", None)

		if "receipt_file" in request.FILES:
			data["receipt_file"] = request.FILES["receipt_file"]

		serializer = EasyFlyStaffRevenueEntrySerializer(data=data, context={"request": request})
		if not serializer.is_valid():
			return api_error(serializer.errors, error_code="VALIDATION_ERROR")

		save_kwargs = {
			"status": "approved" if is_admin else "pending_review",
			"entry_date": timezone.localdate(),
		}
		if isinstance(request.user, StaffUser):
			actor_name = getattr(request.user, "full_name", "") or getattr(request.user, "username", "")
			save_kwargs["entered_by"] = actor_name
			save_kwargs["entered_by_staff_id"] = request.user.id
			if is_admin:
				save_kwargs["reviewed_by"] = actor_name
				save_kwargs["reviewed_by_staff_id"] = request.user.id
				save_kwargs["reviewed_at"] = timezone.now()

		entry = serializer.save(**save_kwargs)

		if "receipt_file" in request.FILES:
			tokens = dict(entry.attachment_name_tokens or {})
			tokens["receipt_file"] = encrypt_text_aes256((request.FILES["receipt_file"].name or "").strip())
			entry.attachment_name_tokens = tokens
			entry.save(update_fields=["attachment_name_tokens", "updated_at"])
			entry.refresh_from_db()

		return api_success(
			"Revenue entry submitted.",
			EasyFlyStaffRevenueEntrySerializer(entry, context={"request": request}).data,
			http_status=status.HTTP_201_CREATED,
		)


class StaffAccuracyDetailAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [StaffRolePermission]
	allowed_staff_roles = ["admin", "ops_manager"]
	required_module = "team_performance"

	def get(self, request, staff_id: int):
		staff = StaffUser.objects.filter(id=staff_id, is_active=True).first()
		if not staff:
			return api_error("Staff user not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		from_date, to_date, error_response = _parse_accuracy_window(request)
		if error_response:
			return error_response

		metrics = calculate_accuracy_score(staff_id=staff.id, from_date=from_date, to_date=to_date)
		rank = calculate_rank_for_period(staff_id=staff.id, from_date=from_date, to_date=to_date)
		payload = {
			"staff_id": staff.id,
			"staff_name": staff.full_name,
			"staff_role": staff.role,
			"rank": rank,
			**metrics,
		}
		return api_success("Staff accuracy fetched successfully.", payload)


class StaffAccuracyAllAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [StaffRolePermission]
	allowed_staff_roles = ["admin", "ops_manager"]
	required_module = "team_performance"

	def get(self, request):
		from_date, to_date, error_response = _parse_accuracy_window(request)
		if error_response:
			return error_response

		rows = list_all_staff_accuracy(from_date=from_date, to_date=to_date)
		return api_success(
			"All staff accuracy fetched successfully.",
			{
				"period": {"from": from_date.isoformat(), "to": to_date.isoformat()},
				"total_staff": len(rows),
				"results": rows,
			},
		)



class StaffPerformanceBadgeAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [StaffRolePermission]
	allowed_staff_roles = ["admin", "ops_manager", "case_processor", "reviewer", "support_agent"]

	def get(self, request):
		if not isinstance(request.user, StaffUser):
			return api_error("Access denied for your role", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

		today = timezone.localdate()
		snapshot = StaffAccuracySnapshot.objects.filter(staff=request.user, snapshot_date=today).first()
		if snapshot:
			badge = snapshot.badge
		else:
			rolling_from = today - timedelta(days=29)
			metrics = calculate_accuracy_score(staff_id=request.user.id, from_date=rolling_from, to_date=today)
			badge = metrics.get("badge", "Needs Improvement")

		return api_success(
			"Performance badge fetched successfully.",
			{
				"staff_id": request.user.id,
				"badge": badge,
			},
		)




class CheckUserExistsAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def post(self, request):
		email = request.data.get("email", "").strip()
		if not email:
			return api_error("Email is required.", error_code="VALIDATION_ERROR")

		exists = AuthUser.objects.filter(email__iexact=email).exists()
		return api_success("User existence checked.", {"exists": exists})


class LogoutAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	def post(self, request):
		refresh = request.data.get("refresh")
		if not refresh:
			return api_error("Refresh token is required.", error_code="MISSING_REFRESH_TOKEN")

		try:
			token = RefreshToken(refresh)
			token.blacklist()
		except Exception:
			return api_error("Invalid refresh token.", error_code="INVALID_REFRESH_TOKEN")

		return api_success("Logout successful.")


from rest_framework_simplejwt.authentication import JWTAuthentication

class MeAPIView(APIView):
    authentication_classes = [JWTAuthentication]   # ✅ ADD THIS
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        core_user = get_or_create_core_user(request.user)
        auth_user_data = AuthUserMeSerializer(request.user).data
        return api_success(
            "Profile fetched successfully.",
            {
                "user": auth_user_data,
                "auth_user": auth_user_data,
                "core_user": {
                    "id": core_user.id,
                    "email": core_user.email,
                    "first_name": core_user.first_name,
                    "last_name": core_user.last_name,
					"nationality": core_user.nationality,
                    "country": core_user.country,
                    "phone_number": core_user.phone_number,
                } if core_user else None,
            },
        )
class RequestForgotPasswordOTPAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def post(self, request):
		from core.recaptcha import captcha_error_response

		captcha_fail = captcha_error_response(request)
		if captcha_fail:
			return captcha_fail

		email = request.data.get("email", "").strip()
		if not email:
			return api_error("Email is required.", error_code="VALIDATION_ERROR")

		auth_user = AuthUser.objects.filter(email=email).first()
		if not auth_user:
			return api_error("Email not found.", error_code="USER_NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		otp = _generate_numeric_otp()
		cache.set(_forgot_password_otp_cache_key(email), otp, timeout=SIGNUP_OTP_EXPIRY_MINUTES * 60)

		try:
			send_mail(
				subject="FlyOCI Password Reset OTP",
				message=f"Your FlyOCI password reset OTP is {otp}. It expires in {SIGNUP_OTP_EXPIRY_MINUTES} minutes. If you didn't request this, ignore this email.",
				from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
				recipient_list=[email],
				html_message=_render_email_html(
					title="Password Reset OTP",
					body_html=(
						"<p>Your FlyOCI OTP code is:</p>"
						"<div style=\"text-align:center;margin:24px 0;\">"
						f"  <span style=\"font-size:36px;font-weight:800;letter-spacing:8px;color:#1a56db;background:#eef4ff;padding:16px 32px;border-radius:10px;display:inline-block;\">{otp}</span>"
						"</div>"
						f"<p style=\"color:#6b7d92;font-size:13px;\">Expires in {SIGNUP_OTP_EXPIRY_MINUTES} minutes. Do not share this code.</p>"
						"<p style=\"color:#6b7d92;font-size:13px;\">If you didn't request this, ignore this email.</p>"
					),
				),
				fail_silently=False,
			)
		except Exception:
			if settings.DEBUG:
				return api_success(
					"OTP generated (DEV mode: email unavailable).",
					{
						"email": email,
						"otp_expires_in_minutes": SIGNUP_OTP_EXPIRY_MINUTES,
						"otp": otp,
					},
				)
			return api_error("Failed to send password reset OTP email.", error_code="SMTP_ERROR", http_status=status.HTTP_500_INTERNAL_SERVER_ERROR)

		return api_success(
			"Password reset OTP sent to email.",
			{
				"email": email,
				"otp_expires_in_minutes": SIGNUP_OTP_EXPIRY_MINUTES,
			},
		)


class ForgotPasswordResetAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def post(self, request):
		email = request.data.get("email", "").strip()
		otp = request.data.get("otp", "").strip()
		new_password = request.data.get("password", "")

		if not email or not otp or not new_password:
			return api_error("Email, OTP, and password are required.", error_code="VALIDATION_ERROR")

		auth_user = AuthUser.objects.filter(email=email).first()
		if not auth_user:
			return api_error("Email not found.", error_code="USER_NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		cached_otp = cache.get(_forgot_password_otp_cache_key(email))
		if not cached_otp:
			return api_error("OTP expired or not requested.", error_code="OTP_EXPIRED", http_status=status.HTTP_400_BAD_REQUEST)
		if otp != cached_otp:
			return api_error("Invalid OTP.", error_code="INVALID_OTP", http_status=status.HTTP_400_BAD_REQUEST)

		if len(new_password) < 8:
			return api_error("Password must be at least 8 characters long.", error_code="INVALID_PASSWORD", http_status=status.HTTP_400_BAD_REQUEST)

		auth_user.set_password(new_password)
		auth_user.save()
		cache.delete(_forgot_password_otp_cache_key(email))

		return api_success("Password reset successfully. You can now login with your new password.")


class VerifyForgotPasswordOTPAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def post(self, request):
		email = request.data.get("email", "").strip()
		otp = request.data.get("otp", "").strip()

		if not email or not otp:
			return api_error("Email and OTP are required.", error_code="VALIDATION_ERROR")

		auth_user = AuthUser.objects.filter(email=email).first()
		if not auth_user:
			return api_error("Email not found.", error_code="USER_NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		cached_otp = cache.get(_forgot_password_otp_cache_key(email))
		if not cached_otp:
			return api_error("OTP expired or not requested.", error_code="OTP_EXPIRED", http_status=status.HTTP_400_BAD_REQUEST)
		if otp != cached_otp:
			return api_error("Invalid OTP.", error_code="INVALID_OTP", http_status=status.HTTP_400_BAD_REQUEST)

		return api_success("OTP verified successfully.")


class RequestChangePasswordOTPAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	def post(self, request):
		email = request.user.email
		otp = _generate_numeric_otp()
		cache.set(_change_password_otp_cache_key(email), otp, timeout=SIGNUP_OTP_EXPIRY_MINUTES * 60)

		try:
			send_mail(
				subject="FlyOCI Change Password OTP",
				message=f"Your FlyOCI change password OTP is {otp}. It expires in {SIGNUP_OTP_EXPIRY_MINUTES} minutes. If you didn't request this, ignore this email.",
				from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
				recipient_list=[email],
				html_message=_render_email_html(
					title="Change Password OTP",
					body_html=(
						"<p>Your FlyOCI OTP code is:</p>"
						"<div style=\"text-align:center;margin:24px 0;\">"
						f"  <span style=\"font-size:36px;font-weight:800;letter-spacing:8px;color:#1a56db;background:#eef4ff;padding:16px 32px;border-radius:10px;display:inline-block;\">{otp}</span>"
						"</div>"
						f"<p style=\"color:#6b7d92;font-size:13px;\">Expires in {SIGNUP_OTP_EXPIRY_MINUTES} minutes. Do not share this code.</p>"
						"<p style=\"color:#6b7d92;font-size:13px;\">If you didn't request this, ignore this email.</p>"
					),
				),
				fail_silently=False,
			)
		except Exception:
			if settings.DEBUG:
				return api_success(
					"OTP generated (DEV mode: email unavailable).",
					{
						"email": email,
						"otp_expires_in_minutes": SIGNUP_OTP_EXPIRY_MINUTES,
						"otp": otp,
					},
				)
			return api_error("Failed to send change password OTP email.", error_code="SMTP_ERROR", http_status=status.HTTP_500_INTERNAL_SERVER_ERROR)

		return api_success(
			"Change password OTP sent to your email.",
			{
				"email": email,
				"otp_expires_in_minutes": SIGNUP_OTP_EXPIRY_MINUTES,
			},
		)


class ChangePasswordAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	def post(self, request):
		email = request.user.email
		otp = request.data.get("otp", "").strip()
		new_password = request.data.get("password", "")

		if not otp or not new_password:
			return api_error("OTP and password are required.", error_code="VALIDATION_ERROR")

		cached_otp = cache.get(_change_password_otp_cache_key(email))
		if not cached_otp:
			return api_error("OTP expired or not requested.", error_code="OTP_EXPIRED", http_status=status.HTTP_400_BAD_REQUEST)
		if otp != cached_otp:
			return api_error("Invalid OTP.", error_code="INVALID_OTP", http_status=status.HTTP_400_BAD_REQUEST)

		if len(new_password) < 8:
			return api_error("Password must be at least 8 characters long.", error_code="INVALID_PASSWORD", http_status=status.HTTP_400_BAD_REQUEST)

		request.user.set_password(new_password)
		request.user.save()
		cache.delete(_change_password_otp_cache_key(email))

		return api_success("Password changed successfully.")



class ServiceListAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def get(self, request):
		queryset = (
			Service.objects.filter(is_active=True)
			.select_related("category")
			.prefetch_related("fee_plans")
			.order_by("service_name")
		)
		return api_success("Services fetched successfully.", ServiceSerializer(queryset, many=True).data)


class ServiceDetailAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def get(self, request, service_id):
		service = Service.objects.filter(id=service_id, is_active=True).first()
		if not service:
			return api_error("Service not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		return api_success("Service fetched successfully.", ServiceSerializer(service).data)


class ServicePriceAPIView(APIView):
	"""Resolve catalog checkout price for a service, optionally by hub country slug."""

	permission_classes = [permissions.AllowAny]
	authentication_classes = []

	def get(self, request, service_id):
		from core.country_pricing import build_service_price_payload

		service = Service.objects.filter(id=service_id, is_active=True).first()
		if not service:
			return api_error("Service not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		country = (request.query_params.get("country") or "").strip()
		return api_success(
			"Service price resolved.",
			build_service_price_payload(service, country),
		)


class ApplicationListCreateAPIView(APIView):
	authentication_classes = [FlexibleApplicationJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated]

	KANBAN_STAGE_VALUES = {
		"NEW_LEAD",
		"ASSESSMENT_PENDING",
		"ASSESSMENT_COMPLETED",
		"DOCUMENTS_REQUIRED",
		"PAYMENT_PENDING",
		"DOCUMENT_UPLOAD_PENDING",
		"FORM_FILLING",
		"REVIEW_PENDING",
		"READY_FOR_SUBMISSION",
		"SUBMITTED",
		"DELIVERED",
		# Legacy aliases kept for normalize / old drag payloads.
		"AUDIT_PENDING",
		"AUDIT_COMPLETED",
		"PASSPORT_QUOTE_PENDING",
	}

	KANBAN_TO_BACKEND_STAGE = {
		"NEW_LEAD": "registered",
		"ASSESSMENT_PENDING": "audit_pending",
		"ASSESSMENT_COMPLETED": "payment_pending",
		"AUDIT_PENDING": "audit_pending",
		"AUDIT_COMPLETED": "payment_pending",
		"DOCUMENTS_REQUIRED": "correction_requested",
		"PAYMENT_PENDING": "payment_pending",
		"UPLOAD_PENDING": "docs_received",
		"DOCUMENT_UPLOAD_PENDING": "docs_received",
		"FORM_FILLING": "in_preparation",
		"REVIEW_PENDING": "in_preparation",
		"READY_FOR_SUBMISSION": "in_preparation",
		"SUBMITTED": "submitted",
		"DELIVERED": "closed",
		"PASSPORT_QUOTE_PENDING": "payment_pending",
	}

	BACKEND_TO_KANBAN_STAGE = {
		"registered": "NEW_LEAD",
		"initial_review": "PAYMENT_PENDING",
		"pending_quote": "PAYMENT_PENDING",
		"email_confirmed": "PAYMENT_PENDING",
		"payment_pending": "PAYMENT_PENDING",
		"paid": "DOCUMENT_UPLOAD_PENDING",
		"audit_pending": "ASSESSMENT_PENDING",
		"docs_received": "ASSESSMENT_PENDING",
		"correction_requested": "DOCUMENTS_REQUIRED",
		"in_preparation": "FORM_FILLING",
		"submitted": "SUBMITTED",
		"decision_received": "DELIVERED",
		"closed": "DELIVERED",
	}

	@classmethod
	def normalize_kanban_stage(cls, raw_stage: str) -> str:
		stage = (raw_stage or "").strip().upper().replace(" ", "_")
		if stage == "AUDIT_PENDING":
			stage = "ASSESSMENT_PENDING"
		elif stage == "AUDIT_COMPLETED":
			stage = "ASSESSMENT_COMPLETED"
		elif stage == "PASSPORT_QUOTE_PENDING":
			stage = "PAYMENT_PENDING"
		if stage in cls.KANBAN_TO_BACKEND_STAGE:
			return stage
		return cls.BACKEND_TO_KANBAN_STAGE.get((raw_stage or "").strip().lower(), "NEW_LEAD")

	@classmethod
	def to_backend_stage(cls, kanban_stage: str) -> str:
		return cls.KANBAN_TO_BACKEND_STAGE.get(cls.normalize_kanban_stage(kanban_stage), "registered")

	@classmethod
	def normalize_persisted_kanban_stage(cls, raw_stage: str) -> str | None:
		normalized = (raw_stage or "").strip().upper().replace(" ", "_")
		if normalized == "UPLOAD_PENDING":
			return "DOCUMENT_UPLOAD_PENDING"
		# Legacy passport quote column → payment pending (catalog fee path).
		if normalized == "PASSPORT_QUOTE_PENDING":
			return "PAYMENT_PENDING"
		# Legacy audit column names → assessment
		if normalized == "AUDIT_PENDING":
			return "ASSESSMENT_PENDING"
		if normalized == "AUDIT_COMPLETED":
			return "ASSESSMENT_COMPLETED"
		if normalized in cls.KANBAN_STAGE_VALUES and normalized not in {"AUDIT_PENDING", "AUDIT_COMPLETED", "PASSPORT_QUOTE_PENDING"}:
			return normalized
		if normalized in {"ASSESSMENT_PENDING", "ASSESSMENT_COMPLETED"}:
			return normalized
		return None

	@classmethod
	def _is_passport_renewal_service(cls, service_type: str) -> bool:
		"""True only for real passport-renewal quote flows — not birth_reg / oci_link_passport / etc."""
		normalized = (service_type or "").strip().lower().replace("-", "_")
		return normalized in {
			"passport_renewal",
			"passport_services",
			"uk_passport_renewal",
		}

	@classmethod
	def _application_is_fully_paid(cls, app: Application) -> bool:
		application_status = (getattr(app, "application_status", "") or "").strip().lower()
		full_payment_status = (getattr(app, "full_payment_status", "") or "").strip().lower()
		return bool(
			getattr(app, "payment_confirmed", False)
			or full_payment_status == "paid"
			or full_payment_status in {"captured", "success", "completed", "settled"}
			or application_status == "paid"
		)

	@classmethod
	def to_kanban_stage(cls, backend_stage: str, app: Application | None = None) -> str:
		normalized = (backend_stage or "").strip().lower()

		# Explicitly dragged stages always win when present.
		if app:
			audit_result = (getattr(app, "audit_result", "") or "").strip().lower()
			application_status = (getattr(app, "application_status", "") or "").strip().lower()
			quote_status = (getattr(app, "quote_status", "") or "").strip().lower()
			full_payment_status = (getattr(app, "full_payment_status", "") or "").strip().lower()
			service_type = (
				getattr(getattr(app, "service", None), "service_type", "")
				or getattr(app, "service_type", "")
				or ""
			).strip().lower()
			audit_fee_paid = bool(getattr(app, "audit_fee_paid", False))
			payment_confirmed = bool(getattr(app, "payment_confirmed", False))
			has_documents = (
				Document.objects.filter(application=app)
				.exclude(file_path__isnull=True)
				.exclude(file_path="")
				.exists()
			)
			is_evisa_case = service_type.startswith("evisa") or "evisa" in service_type
			is_passport_case = cls._is_passport_renewal_service(service_type)
			is_paid = cls._application_is_fully_paid(app)

			# Paid apps must never resolve as Payment Pending (all services).
			if is_paid:
				if normalized in {"closed", "decision_received"}:
					return "DELIVERED"
				if normalized == "submitted":
					return "SUBMITTED"
				if normalized in {"ready_for_submission"}:
					return "READY_FOR_SUBMISSION"
				if has_documents:
					if app is not None and cls._has_open_tasks(app, ("document_review", "audit")):
						return "REVIEW_PENDING"
					return "FORM_FILLING"
				return "DOCUMENT_UPLOAD_PENDING"

			if normalized == "correction_requested" or application_status in {"correction_requested", "reuploaded_pending_review"}:
				return "DOCUMENTS_REQUIRED"

			if audit_result == "red" or application_status == "rejected":
				return "DOCUMENTS_REQUIRED"

			if is_passport_case:
				if not has_documents:
					return "NEW_LEAD"

				if (
					normalized == "initial_review"
					or application_status == "pending_quote"
					or quote_status == "pending_quote"
					or normalized == "pending_quote"
				):
					return "PAYMENT_PENDING"

				if (
					application_status == "quoted"
					or quote_status in {"quoted", "expired", "quote_accepted", "pending_quote"}
				):
					return "PAYMENT_PENDING"

			if is_evisa_case:
				if payment_confirmed or full_payment_status == "paid" or application_status == "paid":
					if normalized in {"closed", "decision_received"}:
						return "DELIVERED"
					if normalized == "submitted":
						return "SUBMITTED"
					if normalized in {"in_preparation", "docs_received"} or has_documents:
						if (
							has_documents
							and app is not None
							and cls._has_open_tasks(app, ("document_review", "audit"))
						):
							return "REVIEW_PENDING"
						return "FORM_FILLING" if has_documents else "DOCUMENT_UPLOAD_PENDING"
					return "DOCUMENT_UPLOAD_PENDING"

				if normalized in {"closed", "decision_received"}:
					return "DELIVERED"

				if normalized == "submitted":
					return "SUBMITTED"

				if normalized == "audit_pending" or application_status == "reuploaded_pending_review":
					return "REVIEW_PENDING"

				if normalized == "docs_received":
					return "REVIEW_PENDING"

				if normalized == "in_preparation":
					return "FORM_FILLING"

				if normalized == "paid":
					return "FORM_FILLING" if has_documents else "DOCUMENT_UPLOAD_PENDING"

				if normalized == "correction_requested":
					return "DOCUMENT_UPLOAD_PENDING"

				if normalized == "email_confirmed" or normalized == "payment_pending" or application_status == "payment_pending":
					return "PAYMENT_PENDING"

				if normalized == "registered" or application_status == "draft":
					return "NEW_LEAD"

				return "FORM_FILLING"

			# PRIORITY 1 - DELIVERED
			if normalized in {"closed", "decision_received"}:
				return "DELIVERED"

			# PRIORITY 2 - SUBMITTED
			if normalized == "submitted":
				return "SUBMITTED"

			persisted = cls.normalize_persisted_kanban_stage(getattr(app, "kanban_stage", "") or "")
			if persisted:
				return persisted

			# PRIORITY 5 - DOCUMENTS REQUIRED
			if audit_result in {"amber", "red"}:
				return "DOCUMENTS_REQUIRED"

			# PRIORITY 6 - ASSESSMENT PENDING
			if audit_fee_paid and normalized in {"audit_pending", "docs_received"} and audit_result == "pending" and not payment_confirmed:
				return "ASSESSMENT_PENDING"

			# PRIORITY 7 - ASSESSMENT PENDING after green pass until staff moves forward
			if audit_result == "green" and not payment_confirmed and full_payment_status != "paid":
				return "ASSESSMENT_PENDING"

			# PRIORITY 8 - PAYMENT PENDING
			if normalized == "payment_pending" or application_status == "payment_pending":
				return "PAYMENT_PENDING"

			# PRIORITY 9 - DOCUMENT UPLOAD PENDING
			if payment_confirmed and not has_documents:
				return "DOCUMENT_UPLOAD_PENDING"

			# PRIORITY 9 - FORM FILLING
			if payment_confirmed and has_documents and normalized == "in_preparation":
				return "FORM_FILLING"

			# // FLYOCI-FIX: BUG-3
			if payment_confirmed:
				logger.warning(
					"Kanban resolver fallback prevented NEW_LEAD for paid application %s",
					getattr(app, "reference_number", "unknown"),
				)
				return "FORM_FILLING" if has_documents else "DOCUMENT_UPLOAD_PENDING"

			# PRIORITY 11 - NEW LEAD fallback
			return "NEW_LEAD"

		resolved = cls.BACKEND_TO_KANBAN_STAGE.get(normalized, cls.normalize_kanban_stage(backend_stage))
		# Never surface legacy column names.
		if resolved == "PASSPORT_QUOTE_PENDING":
			return "PAYMENT_PENDING"
		if resolved == "AUDIT_PENDING":
			return "ASSESSMENT_PENDING"
		if resolved == "AUDIT_COMPLETED":
			return "ASSESSMENT_COMPLETED"
		return resolved

	@classmethod
	def _has_open_tasks(cls, app: Application, task_types: list[str] | tuple[str, ...]) -> bool:
		return Task.objects.filter(
			application=app,
			task_type__in=list(task_types),
			status__in=["new", "in_progress", "blocked"],
		).exists()

	@classmethod
	def resolve_kanban_stage_for_app(cls, app: Application) -> str:
		service_type = (
			getattr(getattr(app, "service", None), "service_type", "")
			or getattr(app, "service_type", "")
			or ""
		).strip().lower()
		is_evisa_case = service_type.startswith("evisa") or "evisa" in service_type
		is_passport_case = cls._is_passport_renewal_service(service_type)
		has_uploaded_documents = (
			Document.objects.filter(application=app)
			.exclude(file_path__isnull=True)
			.exclude(file_path="")
			.exists()
		)
		persisted = cls.normalize_persisted_kanban_stage(getattr(app, "kanban_stage", "") or "")
		is_paid = cls._application_is_fully_paid(app)
		current_stage = (app.current_stage or "").strip().lower()
		application_status = (app.application_status or "").strip().lower()

		# Paid applications: never keep Payment Pending (all services including passport/apostille).
		if is_paid:
			# Terminal backend state always wins over a stale persisted FORM_FILLING / REVIEW_PENDING.
			if current_stage in {"closed", "decision_received"} or application_status in {
				"completed",
				"dispatched",
			}:
				return "DELIVERED"
			if current_stage == "submitted" or application_status == "submitted":
				return "DELIVERED" if persisted == "DELIVERED" else "SUBMITTED"
			# No documents yet → Document Upload Pending (never Form Filling).
			if not has_uploaded_documents:
				return "DOCUMENT_UPLOAD_PENDING"
			# Open document review must show as Review Pending — not Form Filling —
			# so Pipeline matches Workload task reality.
			if cls._has_open_tasks(app, ("document_review", "audit")):
				return "REVIEW_PENDING"
			if persisted in {"READY_FOR_SUBMISSION", "SUBMITTED", "DELIVERED", "REVIEW_PENDING", "FORM_FILLING"}:
				return persisted
			return "FORM_FILLING"

		# Assessment paid, customer still has to upload — not Assessment Pending / Under Review.
		if (
			not has_uploaded_documents
			and (
				bool(getattr(app, "audit_fee_paid", False))
				or application_status == "audit_pending"
				or current_stage == "audit_pending"
			)
			and application_status not in {"rejected", "correction_requested"}
		):
			return "DOCUMENT_UPLOAD_PENDING"

		# Passport renewal rule: unpaid cases go to payment pending even before documents.
		if is_passport_case and not has_uploaded_documents:
			return "PAYMENT_PENDING"

		# Passport renewal with docs: derive stage so legacy quote states map to PAYMENT_PENDING
		# even when kanban_stage was persisted as NEW_LEAD / PASSPORT_QUOTE_PENDING.
		if is_passport_case:
			return cls.to_kanban_stage(app.current_stage, app)

		if is_evisa_case:
			# Preserve explicit forward moves in EVisa flow even when status remains reuploaded_pending_review.
			if persisted in {"READY_FOR_SUBMISSION", "SUBMITTED", "DELIVERED"}:
				return persisted

			if current_stage == "docs_received" or application_status == "reuploaded_pending_review":
				return cls.to_kanban_stage(app.current_stage, app)

		# Respect persisted kanban_stage (including Assessment Completed resting state).
		if persisted:
			return persisted

		audit_result = (getattr(app, "audit_result", "") or "").strip().lower()
		if audit_result == "green" and not is_paid:
			return "ASSESSMENT_PENDING"

		# Auto-derived resolution path for legacy rows where kanban_stage is not set.
		return cls.to_kanban_stage(app.current_stage, app)

	@staticmethod
	def _is_staff_request(request) -> bool:
		return isinstance(getattr(request, "user", None), StaffUser)

	@staticmethod
	def _resolve_service_from_type(raw_service_type):
		service_type = (raw_service_type or "").strip().lower().replace("-", "_")
		alias_map = {
			"new_oci": "new_oci",
			"oci_renewal": "oci_renewal",
			"oci_update": "oci_update",
			"apostille": "apostille",
			"apostille_services": "apostille",
			"passport_renewal": "passport_renewal",
			"passportrenewal": "passport_renewal",
			"indian_evisa": "evisa_1year",
			"evisa": "evisa_1year",
			"e_visa": "evisa_1year",
			"e_visa_1year": "evisa_1year",
			"e_visa_5year": "evisa_5year",
		}

		normalized = alias_map.get(service_type, service_type)
		if not normalized:
			return None

		service = Service.objects.filter(is_active=True, service_type=normalized).order_by("id").first()
		if service:
			return service

		if normalized == "evisa_1year":
			return Service.objects.filter(
				is_active=True,
				service_type__in=["evisa_1year", "evisa_5year"],
			).order_by("id").first()

		if normalized == "apostille":
			return Service.objects.filter(is_active=True, service_name__icontains="apostille").order_by("id").first()

		return None

	def get(self, request):
		task_prefetch = Prefetch(
			"tasks",
			queryset=Task.objects.select_related("assigned_staff").order_by("-updated_at", "-id"),
		)
		# Express / Urgent fee plans float to the top of the staff pipeline.
		express_rank = Case(
			When(
				Q(fee_plan_code__iexact="express")
				| Q(fee_plan_code__istartswith="express")
				| Q(fee_plan_code__iendswith="__express")
				| Q(fee_plan_code__iexact="urgent")
				| Q(fee_plan_code__istartswith="urgent"),
				then=1,
			),
			default=0,
			output_field=IntegerField(),
		)
		pending_misc_charge_count = Count(
			"misc_charges",
			filter=Q(misc_charges__status="sent"),
			distinct=True,
		)
		if self._is_staff_request(request):
			# Continuously auto-assign any leftover unassigned queue (no button click).
			# Managers see the full board; line staff only see cases they currently own.
			try:
				from core.services.task_assignment_service import (
					auto_assign_unassigned_tasks,
					count_unassigned_pending_tasks,
				)

				if count_unassigned_pending_tasks() > 0:
					auto_assign_unassigned_tasks()
			except Exception:
				logger.exception("Silent auto-assign on applications list failed")

			queryset = (
				Application.objects.select_related("service", "user")
				.prefetch_related(task_prefetch)
				.annotate(express_rank=express_rank, pending_misc_charge_count=pending_misc_charge_count)
				.order_by("-express_rank", "created_at")
			)
			# Case staff only see applications they currently own (Overview assignee).
			# Admin / ops keep the full pipeline board.
			queryset = filter_applications_for_staff(queryset, request.user)
		else:
			core_user = get_or_create_core_user(request.user)
			queryset = (
				Application.objects.filter(customer_application_q(core_user))
				.select_related("service", "user", "created_by")
				.prefetch_related(task_prefetch)
				.annotate(pending_misc_charge_count=pending_misc_charge_count)
				.order_by("-created_at")
			)
		if not self._is_staff_request(request):
			for app in queryset:
				_refresh_unpaid_pricing_snapshot(app)
		serialized = ApplicationSerializer(queryset, many=True).data
		for index, app in enumerate(queryset):
			serialized[index]["stage"] = self.resolve_kanban_stage_for_app(app)
		return api_success("Applications fetched successfully.", serialized)

	def post(self, request):
		core_user = get_or_create_core_user(request.user)
		data = request.data.copy()

		if not data.get("service"):
			service = self._resolve_service_from_type(data.get("service_type"))
			if service:
				data["service"] = service.id

		if not data.get("service"):
			return api_error(
				{"service": ["This field is required. Provide service id or a valid service_type."]},
				error_code="VALIDATION_ERROR",
			)

		serializer = ApplicationSerializer(data=data)
		if not serializer.is_valid():
			return api_error(serializer.errors, error_code="VALIDATION_ERROR")

		fee_plan_code = str(data.get("fee_plan_code") or "").strip()
		prefer_express_raw = data.get("prefer_express")
		if prefer_express_raw is None:
			prefer_express_raw = data.get("is_express")
		if prefer_express_raw is not None:
			if isinstance(prefer_express_raw, bool) and prefer_express_raw:
				fee_plan_code = fee_plan_code or "express"
			elif str(prefer_express_raw).lower() in ("true", "1", "yes"):
				fee_plan_code = fee_plan_code or "express"

		# Ensure a unique placeholder token so MySQL unique constraint never collides on empty string.
		app = serializer.save(
			user=core_user,
			reference_number=generate_reference_number(),
			magic_link_token=uuid4().hex,
			current_stage="registered",
			application_status="draft",
			fee_plan_code=fee_plan_code,
		)
		_apply_audit_snapshot(app)
		_append_audit_log(
			app,
			action="application_created",
			actor=f"customer:{core_user.email or core_user.id}",
			metadata={
				"current_stage": app.current_stage,
				"application_status": app.application_status,
				"fee_plan_code": app.fee_plan_code,
			},
		)
		app.save(update_fields=["audit_logs", "updated_at"])
		_send_application_created_email(app)
		return api_success(
			"Application created successfully.",
			ApplicationSerializer(app).data,
			http_status=status.HTTP_201_CREATED,
		)


class ApplicationCreateAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	def post(self, request):
		core_user = get_or_create_core_user(request.user)
		service = None
		raw_service_id = request.data.get("service")
		if raw_service_id not in (None, ""):
			try:
				service = Service.objects.filter(is_active=True, pk=int(raw_service_id)).first()
			except (TypeError, ValueError):
				service = None
		if not service:
			service = ApplicationListCreateAPIView._resolve_service_from_type(request.data.get("service_type"))
		if not service:
			return api_error(
				{"service_type": ["This field is required. Provide a valid service_type."]},
				error_code="VALIDATION_ERROR",
			)

		service_type = (service.service_type or "").strip().lower()
		if "apostille" in service_type:
			case_type = "apostille"
		elif service_type.startswith("evisa"):
			case_type = "evisa"
		elif "passport" in service_type:
			case_type = "passport"
		else:
			case_type = "oci"

		reference_number = generate_reference_number()
		file_number = reference_number if case_type == "evisa" else None

		applicant_name = str(request.data.get("applicant_name") or "").strip()
		applicant_email = str(request.data.get("applicant_email") or "").strip()
		applicant_mobile = str(request.data.get("applicant_mobile") or "").strip()
		applicant_from = str(request.data.get("applying_from") or "").strip()
		pricing_country_slug = str(
			request.data.get("pricing_country_slug")
			or request.data.get("pricing_country")
			or request.data.get("country")
			or ""
		).strip().lower()
		verification_token = str(
			request.data.get("applicant_email_verification_token")
			or request.data.get("email_verification_token")
			or ""
		).strip()
		has_prior_evisa_raw = request.data.get("has_prior_evisa")
		has_prior_evisa = None
		if has_prior_evisa_raw is not None:
			if isinstance(has_prior_evisa_raw, bool):
				has_prior_evisa = has_prior_evisa_raw
			elif str(has_prior_evisa_raw).lower() in ("true", "1", "yes"):
				has_prior_evisa = True
			elif str(has_prior_evisa_raw).lower() in ("false", "0", "no"):
				has_prior_evisa = False

		prior_evisa_type = str(request.data.get("prior_evisa_type") or "").strip()
		prior_evisa_start_date = request.data.get("prior_evisa_start_date") or None
		prior_evisa_end_date = request.data.get("prior_evisa_end_date") or None
		prior_evisa_disclosed_at = timezone.now() if has_prior_evisa is not None else None

		note_parts = []
		if applicant_name:
			note_parts.append(f"Applicant: {applicant_name}")
		if applicant_email:
			note_parts.append(f"Email: {applicant_email}")
		if applicant_mobile:
			note_parts.append(f"Mobile: {applicant_mobile}")
		if applicant_from:
			note_parts.append(f"Applying from: {applicant_from}")
		if has_prior_evisa is True:
			note_parts.append(f"Prior e-Visa: {prior_evisa_type} ({prior_evisa_start_date} to {prior_evisa_end_date})")
		elif has_prior_evisa is False:
			note_parts.append("Prior e-Visa: None")
		applicant_notes = " | ".join(note_parts)

		try:
			owner_user, created_by_user = resolve_application_owner_for_create(
				core_user,
				applicant_email=applicant_email,
				applicant_name=applicant_name,
				applicant_mobile=applicant_mobile,
				verification_token=verification_token,
			)
		except ValueError as exc:
			return api_error(str(exc), error_code="EMAIL_NOT_VERIFIED", http_status=status.HTTP_400_BAD_REQUEST)

		duplicate = find_duplicate_open_application(
			payer=core_user,
			owner_user=owner_user,
			service=service,
			applicant_name=applicant_name,
		)
		if duplicate:
			service_label = (
				getattr(getattr(duplicate, "service", None), "service_name", "")
				or getattr(service, "service_name", "")
				or "this service"
			)
			return api_error(
				(
					f"An open application already exists for this person and {service_label} "
					f"({duplicate.reference_number}). Continue that case instead of starting a new one."
				),
				error_code="DUPLICATE_APPLICATION",
				http_status=status.HTTP_409_CONFLICT,
			)

		fee_plan_code = str(request.data.get("fee_plan_code") or "").strip()
		prefer_express_raw = request.data.get("prefer_express")
		if prefer_express_raw is None:
			prefer_express_raw = request.data.get("is_express")
		if prefer_express_raw is not None:
			if isinstance(prefer_express_raw, bool) and prefer_express_raw:
				fee_plan_code = fee_plan_code or "express"
			elif str(prefer_express_raw).lower() in ("true", "1", "yes"):
				fee_plan_code = fee_plan_code or "express"

		if service.service_type == "combo":
			try:
				with transaction.atomic():
					combo_group = ComboGroup.objects.create(
						user=core_user,
						combo_service=service,
						reference_number=reference_number,
						total_amount_pence=int(service.total_fee * 100),
						payment_confirmed=False
					)

					created_apps = []
					for component in service.combo_components.all():
						comp_ref_number = generate_reference_number()
						
						comp_case_type = Service.category_slug_for_service_type(component.service_type)
						if not comp_case_type:
							raise ValueError(f"Component service '{component.service_name}' (type={component.service_type}) has no valid case_type mapping; cannot include in combo.")
						
						comp_file_number = comp_ref_number if comp_case_type == "evisa" else None
						
						app = Application.objects.create(
							user=owner_user,
							created_by=created_by_user,
							service=component,
							case_type=comp_case_type,
							reference_number=comp_ref_number,
							file_number=comp_file_number,
							magic_link_token=uuid4().hex,
							current_stage="registered",
							application_status="draft",
							fee_plan_code=fee_plan_code,
							pricing_country_slug=pricing_country_slug,
							audit_fee_pence=_audit_fee_pence(component, pricing_country_slug),
							notes=applicant_notes,
							has_prior_evisa=has_prior_evisa,
							prior_evisa_type=prior_evisa_type,
							prior_evisa_start_date=prior_evisa_start_date,
							prior_evisa_end_date=prior_evisa_end_date,
							prior_evisa_disclosed_at=prior_evisa_disclosed_at,
							combo_group=combo_group
						)
						_apply_audit_snapshot(app)
						_append_audit_log(
							app,
							action="application_created",
							actor=f"customer:{core_user.email or core_user.id}",
							metadata={
								"current_stage": app.current_stage,
								"application_status": app.application_status,
								"fee_plan_code": app.fee_plan_code,
								"combo_group": combo_group.reference_number
							},
						)
						app.save(update_fields=["audit_logs", "updated_at"])
						_send_application_created_email(app)
						created_apps.append(app.reference_number)

					return api_success(
						"Combo created successfully.",
						{
							"combo_reference_number": combo_group.reference_number,
							"application_references": created_apps,
							"status": "created",
						},
						http_status=status.HTTP_201_CREATED,
					)
			except ValueError as e:
				return api_error(str(e), error_code="INVALID_COMBO_COMPONENT", http_status=status.HTTP_400_BAD_REQUEST)
		else:
			app = Application.objects.create(
				user=owner_user,
				created_by=created_by_user,
				service=service,
				case_type=case_type,
				reference_number=reference_number,
				file_number=file_number,
				magic_link_token=uuid4().hex,
				current_stage="registered",
				application_status="draft",
				fee_plan_code=fee_plan_code,
				pricing_country_slug=pricing_country_slug,
				audit_fee_pence=_audit_fee_pence(service, pricing_country_slug),
				notes=applicant_notes,
				has_prior_evisa=has_prior_evisa,
				prior_evisa_type=prior_evisa_type,
				prior_evisa_start_date=prior_evisa_start_date,
				prior_evisa_end_date=prior_evisa_end_date,
				prior_evisa_disclosed_at=prior_evisa_disclosed_at,
			)
			_apply_audit_snapshot(app)
			_append_audit_log(
				app,
				action="application_created",
				actor=f"customer:{core_user.email or core_user.id}",
				metadata={
					"current_stage": app.current_stage,
					"application_status": app.application_status,
					"fee_plan_code": app.fee_plan_code,
					"owner_email": getattr(owner_user, "email", None),
					"created_by_email": getattr(created_by_user, "email", None) if created_by_user else None,
				},
			)
			app.save(update_fields=["audit_logs", "updated_at"])
			_send_application_created_email(app)
			return api_success(
				"Application created successfully.",
				{
					"application_id": str(app.id),
					"status": "created",
					"reference_number": app.reference_number,
					"owner_email": getattr(owner_user, "email", None),
					"created_for_other": bool(created_by_user),
				},
				http_status=status.HTTP_201_CREATED,
			)


class ApplicationDetailAPIView(APIView):
	authentication_classes = [FlexibleApplicationJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated]

	def get_object(self, request, reference_number):
		ref = str(reference_number or "").strip()
		if isinstance(getattr(request, "user", None), StaffUser):
			app = Application.objects.filter(reference_number__iexact=ref).select_related("service", "user").first()
			if app is None or not staff_can_access_application(request.user, app):
				return None
			return app
		core_user = get_or_create_core_user(request.user)
		return Application.objects.filter(customer_application_q(core_user), reference_number__iexact=ref).select_related("service", "user", "created_by").first()

	def get(self, request, reference_number):
		app = self.get_object(request, reference_number)
		if not app:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		if not isinstance(getattr(request, "user", None), StaffUser):
			app = _refresh_unpaid_pricing_snapshot(app)
		elif ApplicationListCreateAPIView.resolve_kanban_stage_for_app(app) == "REVIEW_PENDING":
			try:
				from core.services.form_review_task_service import ensure_form_review_task

				ensure_form_review_task(app.id)
			except Exception:
				logger.exception("ensure_form_review_task failed for %s", reference_number)
		response_data = ApplicationSerializer(app).data
		response_data["stage"] = ApplicationListCreateAPIView.resolve_kanban_stage_for_app(app)
		findings_payload = _latest_audit_findings_payload(app)
		flagged_documents = _normalize_flagged_documents(app)
		response_data["latest_audit_findings"] = findings_payload
		response_data["flagged_documents"] = flagged_documents
		response_data["latest_audit_findings_payload"] = {
			"findings": findings_payload,
			"flagged_documents": flagged_documents,
		}
		response_data["document_overview"] = _build_uploaded_requested_overview(app)
		admin_messages, reupload_requests = _build_admin_message_feed(app)
		response_data["admin_messages"] = admin_messages
		response_data["reupload_requests"] = reupload_requests
		response_data["unified_status"] = _resolve_unified_status(app)
		if _is_passport_renewal_application(app):
			quote_amount_pence = app.quote_amount_pence
			if quote_amount_pence is None and app.quoted_fee is not None:
				quote_amount_pence = to_minor_units(app.quoted_fee, _audit_currency())
			response_data["passport_quote"] = {
				"quote_status": app.quote_status,
				"quote_amount_pence": quote_amount_pence,
				"quote_notes": app.quote_notes or None,
				"quote_set_at": app.quote_set_at,
				"quote_expires_at": app.quote_expires_at,
				"can_set_quote": False,
			}
		return api_success("Application fetched successfully.", response_data)

	def put(self, request, reference_number):
		app = self.get_object(request, reference_number)
		if not app:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		serializer = ApplicationSerializer(app, data=request.data, partial=True)
		if not serializer.is_valid():
			return api_error(serializer.errors, error_code="VALIDATION_ERROR")
		serializer.save()
		return api_success("Application updated successfully.", serializer.data)

	def patch(self, request, reference_number):
		if not isinstance(getattr(request, "user", None), StaffUser):
			return api_error("Access denied for your role", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

		app = Application.objects.filter(reference_number=reference_number).first()
		if not app:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		denied = _deny_if_staff_lacks_application_access(request.user, app)
		if denied:
			return denied

		if "stage" not in request.data:
			return api_error("stage is required.", error_code="VALIDATION_ERROR")

		requested_stage = ApplicationListCreateAPIView.normalize_kanban_stage(request.data.get("stage", ""))
		if requested_stage == "AUDIT_PENDING":
			requested_stage = "ASSESSMENT_PENDING"
		elif requested_stage == "AUDIT_COMPLETED":
			requested_stage = "ASSESSMENT_COMPLETED"

		denied_stage = _deny_if_staff_cannot_advance_stage(request.user, app, requested_stage)
		if denied_stage:
			return denied_stage

		stage_before = (app.current_stage or "").strip().lower()
		status_before = (app.application_status or "").strip().lower()

		next_backend_stage = ApplicationListCreateAPIView.to_backend_stage(requested_stage)
		next_application_status = _application_status_from_stage(next_backend_stage)
		if requested_stage == "READY_FOR_SUBMISSION":
			next_backend_stage = "in_preparation"
			next_application_status = "under_review"
		elif requested_stage == "SUBMITTED":
			next_backend_stage = "submitted"
			next_application_status = "submitted"
		elif requested_stage == "DELIVERED":
			next_backend_stage = "closed"
			next_application_status = "completed"

		app.kanban_stage = requested_stage
		app.current_stage = next_backend_stage
		app.application_status = next_application_status
		app.save(update_fields=["kanban_stage", "current_stage", "application_status", "updated_at"])

		try:
			from core.services.task_completion_service import sync_workload_tasks_for_stage

			sync_workload_tasks_for_stage(
				app,
				stage_after=(app.current_stage or "").strip().lower(),
				status_after=(app.application_status or "").strip().lower(),
				kanban_stage=requested_stage,
				actor=request.user if isinstance(request.user, StaffUser) else None,
			)
		except Exception:
			logger.exception("sync_workload_tasks_for_stage failed for %s", reference_number)

		if stage_before != (app.current_stage or "").strip().lower() or status_before != (
			app.application_status or ""
		).strip().lower():
			_append_audit_log(
				app,
				action="admin_stage_update",
				actor=f"staff:{request.user.username}",
				metadata={
					"from_stage": stage_before,
					"to_stage": app.current_stage,
					"from_status": status_before,
					"to_status": app.application_status,
				},
			)
			app.save(update_fields=["audit_logs", "updated_at"])

		response_data = ApplicationSerializer(app).data
		response_data["stage"] = requested_stage
		return api_success("Application stage updated successfully.", response_data)

	def delete(self, request, reference_number):
		app = self.get_object(request, reference_number)
		if not app:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		app.delete()
		return api_success("Application deleted successfully.")


class ApplicationPricingCountryAPIView(APIView):
	"""Customer sets pricing country so CountryServiceOffering can adjust checkout amounts."""

	authentication_classes = [FlexibleApplicationJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated]

	@transaction.atomic
	def post(self, request, reference_number):
		core_user = get_or_create_core_user(request.user)
		app = (
			Application.objects.filter(customer_application_q(core_user), reference_number=reference_number)
			.select_related("service")
			.first()
		)
		if not app:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		if bool(app.payment_confirmed or app.full_payment_status == "paid"):
			return api_error(
				"Payment already completed — pricing country cannot be changed.",
				error_code="VALIDATION_ERROR",
			)

		slug = str(
			request.data.get("pricing_country_slug")
			or request.data.get("country")
			or request.data.get("country_slug")
			or ""
		).strip().lower()

		app.pricing_country_slug = slug
		app.save(update_fields=["pricing_country_slug", "updated_at"])
		app = _apply_audit_snapshot(app)

		from core.country_pricing import get_active_country_offering

		offering = get_active_country_offering(app.service, slug) if slug else None
		return api_success(
			"Pricing country updated.",
			{
				"reference_number": app.reference_number,
				"pricing_country_slug": app.pricing_country_slug,
				"service_total_pence": app.service_total_pence,
				"audit_fee_pence": app.audit_fee_pence,
				"audit_credit_pence": app.audit_credit_pence,
				"amount_due_pence": app.amount_due_pence,
				"price_source": "country_override" if offering is not None else "base",
			},
		)


class ApplicationStatusAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	def get(self, request, reference_number):
		core_user = get_or_create_core_user(request.user)
		app = Application.objects.filter(customer_application_q(core_user), reference_number=reference_number).first()
		if not app:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		return api_success(
			"Application status fetched successfully.",
			{
				"reference_number": app.reference_number,
				"application_status": app.application_status,
				"updated_at": app.updated_at,
			},
		)


class ApplicationDetailByIdAPIView(APIView):
	authentication_classes = [FlexibleApplicationJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated]

	def _get_object(self, request, application_id: int):
		if isinstance(getattr(request, "user", None), StaffUser):
			app = Application.objects.filter(id=application_id).select_related("service", "user").first()
			if app is None or not staff_can_access_application(request.user, app):
				return None
			return app
		core_user = get_or_create_core_user(request.user)
		return Application.objects.filter(customer_application_q(core_user), id=application_id).select_related("service", "user", "created_by").first()

	def get(self, request, application_id):
		app = self._get_object(request, application_id)
		if not app:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		resolved_stage = ApplicationListCreateAPIView.resolve_kanban_stage_for_app(app)
		if resolved_stage == "REVIEW_PENDING":
			try:
				from core.services.form_review_task_service import ensure_form_review_task

				ensure_form_review_task(app.id)
			except Exception:
				logger.exception("ensure_form_review_task failed for application %s", application_id)

		response_data = ApplicationSerializer(app).data
		response_data["stage"] = ApplicationListCreateAPIView.resolve_kanban_stage_for_app(app)
		findings_payload = _latest_audit_findings_payload(app)
		flagged_documents = _normalize_flagged_documents(app)
		response_data["latest_audit_findings"] = findings_payload
		response_data["flagged_documents"] = flagged_documents
		response_data["latest_audit_findings_payload"] = {
			"findings": findings_payload,
			"flagged_documents": flagged_documents,
		}
		response_data["document_overview"] = _build_uploaded_requested_overview(app)
		admin_messages, reupload_requests = _build_admin_message_feed(app)
		response_data["admin_messages"] = admin_messages
		response_data["reupload_requests"] = reupload_requests
		response_data["unified_status"] = _resolve_unified_status(app)
		return api_success("Application fetched successfully.", response_data)

	def patch(self, request, application_id):
		if not isinstance(getattr(request, "user", None), StaffUser):
			return api_error("Access denied for your role", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

		correction_cause = (request.data.get("correction_cause") or "").strip().lower()
		if correction_cause and correction_cause not in {"staff_error", "customer_error"}:
			return api_error(
				"correction_cause must be staff_error or customer_error.",
				error_code="VALIDATION_ERROR",
				http_status=status.HTTP_400_BAD_REQUEST,
			)

		app = Application.objects.filter(id=application_id).first()
		if not app:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		denied = _deny_if_staff_lacks_application_access(request.user, app)
		if denied:
			return denied

		updated_fields = ["updated_at"]
		stage_before = (app.current_stage or "").strip().lower()
		status_before = (app.application_status or "").strip().lower()
		service_type = (
			getattr(getattr(app, "service", None), "service_type", "")
			or getattr(app, "service_type", "")
			or ""
		).strip().lower()
		is_evisa_case = service_type.startswith("evisa") or "evisa" in service_type

		if "stage" in request.data:
			requested_stage = ApplicationListCreateAPIView.normalize_kanban_stage(request.data.get("stage", ""))
			kanban_before = (app.kanban_stage or "").strip().upper() or ApplicationListCreateAPIView.resolve_kanban_stage_for_app(app)
			if requested_stage in {"ASSESSMENT_PENDING", "AUDIT_PENDING"} and app.current_stage == "correction_requested":
				all_reuploaded, _, missing_documents = _all_flagged_documents_reuploaded(app)
				if not all_reuploaded:
					return api_error(
						{
							"message": "Cannot move to Assessment Pending. Some flagged documents are still missing re-uploads.",
							"missing_documents": missing_documents,
						},
						error_code="MISSING_REUPLOADS",
						http_status=status.HTTP_400_BAD_REQUEST,
					)
			# Persist canonical assessment stage names (not legacy audit labels).
			if requested_stage == "AUDIT_PENDING":
				requested_stage = "ASSESSMENT_PENDING"
			elif requested_stage == "AUDIT_COMPLETED":
				requested_stage = "ASSESSMENT_COMPLETED"

			audit_result = (getattr(app, "audit_result", "") or "").strip().lower()
			is_paid = ApplicationListCreateAPIView._application_is_fully_paid(app)

			# Paid apps must never be forced back into Payment Pending (all services).
			if requested_stage == "PAYMENT_PENDING" and is_paid:
				has_docs = (
					Document.objects.filter(application=app)
					.exclude(file_path__isnull=True)
					.exclude(file_path="")
					.exists()
				)
				requested_stage = "FORM_FILLING" if has_docs else "DOCUMENT_UPLOAD_PENDING"

			denied_stage = _deny_if_staff_cannot_advance_stage(request.user, app, requested_stage)
			if denied_stage:
				return denied_stage

			is_auto_advanced = bool(request.data.get("auto_advanced", False))
			app.kanban_stage = requested_stage
			updated_fields.append("kanban_stage")
			if requested_stage != kanban_before:
				action_name = "staff_stage_auto_advanced" if is_auto_advanced else "staff_stage_advanced"
				_append_audit_log(
					app,
					action=action_name,
					actor=f"staff:{request.user.username}",
					metadata={
						"from_stage": kanban_before,
						"to_stage": requested_stage,
						"auto_advanced": is_auto_advanced,
						"manual_override": not is_auto_advanced,
					},
				)
				updated_fields.append("audit_logs")

				outgoing_task_types = STAGE_TASK_TYPES.get(kanban_before, ())
				if outgoing_task_types:
					_complete_open_tasks_matching(
						app,
						reason=f"Auto-completed on advance to {requested_stage} by {request.user.username}."
						if is_auto_advanced
						else f"Task completed on stage move to {requested_stage} by {request.user.username}.",
						task_types=list(outgoing_task_types),
					)

				if requested_stage == "DELIVERED":
					_complete_open_tasks_matching(
						app,
						reason=f"Case closed/delivered by {request.user.username}.",
					)
				elif requested_stage == "REVIEW_PENDING":
					_ensure_review_task_and_ops_notification(app)

			next_backend_stage = ApplicationListCreateAPIView.to_backend_stage(requested_stage)
			next_application_status = _application_status_from_stage(next_backend_stage)

			if is_evisa_case and requested_stage == "DOCUMENT_UPLOAD_PENDING":
				next_backend_stage = "correction_requested"
				next_application_status = "correction_requested"
				app.correction_requested_at = timezone.now()
				updated_fields.append("correction_requested_at")

			if requested_stage == "READY_FOR_SUBMISSION":
				next_backend_stage = "in_preparation"
				next_application_status = "under_review"
			elif requested_stage == "SUBMITTED":
				next_backend_stage = "submitted"
				next_application_status = "submitted"
			elif requested_stage == "DELIVERED":
				next_backend_stage = "closed"
				next_application_status = "completed"

			app.current_stage = next_backend_stage
			app.application_status = next_application_status
			updated_fields.extend(["current_stage", "application_status"])
		else:
			requested_stage = ApplicationListCreateAPIView.resolve_kanban_stage_for_app(app)

		if "notes" in request.data:
			from core.utils.customer_name import merge_notes_preserving_applicant

			app.notes = merge_notes_preserving_applicant(app.notes, request.data.get("notes", ""))
			updated_fields.append("notes")

		priority_flag = str(request.data.get("priority", "")).strip().lower()
		is_high_priority = bool(request.data.get("is_high_priority", False)) or priority_flag in {"high", "urgent", "critical"}
		if is_high_priority:
			_one_time_alert(
				key=f"priority:high:{app.id}:{timezone.localdate().isoformat()}",
				alert_type="system",
				severity="high",
				title="High-priority case marked",
				message=f"{app.reference_number} was marked as high priority.",
				source_reference=app.reference_number,
				metadata={"application_id": app.id, "notify_roles": ["ops_manager"]},
			)
			_send_ops_manager_alert_email(
				subject="FlyOCI - High Priority Case",
				message=f"{app.reference_number} has been marked high priority and requires immediate attention.",
			)

		if "flagged_documents" in request.data:
			raw_flagged_documents = request.data.get("flagged_documents") or []
			normalized_flagged_documents: list[dict] = []
			if isinstance(raw_flagged_documents, list):
				for index, item in enumerate(raw_flagged_documents):
					if isinstance(item, dict):
						normalized_flagged_documents.append(
							{
								"doc_id": str(item.get("doc_id") or item.get("document_type") or "").strip(),
								"doc_name": str(item.get("doc_name") or item.get("document_name") or "").strip(),
								"issue": str(item.get("issue") or item.get("issue_reason") or "").strip(),
								"required_action": str(item.get("required_action") or "").strip(),
								"status": "needs_fix",
							}
						)
					else:
						name_value = str(item).strip()
						if not name_value:
							continue
						normalized_flagged_documents.append(
							{
								"doc_id": f"flagged-{index + 1}",
								"doc_name": name_value,
								"issue": f"{name_value} requires correction.",
								"required_action": f"Review and correct {name_value}.",
								"status": "needs_fix",
							}
						)
			app.flagged_documents = normalized_flagged_documents
			updated_fields.append("flagged_documents")

		if "current_stage" in request.data:
			requested_current_stage = str(request.data.get("current_stage", "")).strip().lower()
			valid_current_stages = {choice[0] for choice in Application.STAGE_CHOICES}
			if requested_current_stage and requested_current_stage in valid_current_stages:
				app.current_stage = requested_current_stage
				app.application_status = _application_status_from_stage(requested_current_stage)
				updated_fields.extend(["current_stage", "application_status"])

		if "submission_date" in request.data:
			submission_date_raw = str(request.data.get("submission_date", "")).strip()
			if submission_date_raw:
				try:
					parsed_dt = datetime.fromisoformat(submission_date_raw)
					if timezone.is_naive(parsed_dt):
						parsed_dt = timezone.make_aware(parsed_dt)
					app.submission_date = parsed_dt
				except ValueError:
					return api_error("submission_date must be ISO datetime format.", error_code="VALIDATION_ERROR")
			else:
				app.submission_date = None
			updated_fields.append("submission_date")

		if "approval_date" in request.data:
			approval_date_raw = str(request.data.get("approval_date", "")).strip()
			if approval_date_raw:
				try:
					parsed_dt = datetime.fromisoformat(approval_date_raw)
					if timezone.is_naive(parsed_dt):
						parsed_dt = timezone.make_aware(parsed_dt)
					app.approval_date = parsed_dt
				except ValueError:
					return api_error("approval_date must be ISO datetime format.", error_code="VALIDATION_ERROR")
			else:
				app.approval_date = None
			updated_fields.append("approval_date")

		if "completion_date" in request.data:
			completion_date_raw = str(request.data.get("completion_date", "")).strip()
			if completion_date_raw:
				try:
					parsed_dt = datetime.fromisoformat(completion_date_raw)
					if timezone.is_naive(parsed_dt):
						parsed_dt = timezone.make_aware(parsed_dt)
					app.completion_date = parsed_dt
				except ValueError:
					return api_error("completion_date must be ISO datetime format.", error_code="VALIDATION_ERROR")
			else:
				app.completion_date = None
			updated_fields.append("completion_date")

		mark_stage_completed = bool(request.data.get("mark_stage_completed", False))
		if mark_stage_completed:
			stage_to_complete = ApplicationListCreateAPIView.normalize_kanban_stage(
				str(request.data.get("stage") or app.kanban_stage or "")
			)
			if not stage_to_complete:
				return api_error("stage is required when mark_stage_completed is true.", error_code="VALIDATION_ERROR")
			ok_complete, complete_message = staff_can_mark_stage_completed(
				request.user,
				app,
				stage=stage_to_complete,
			)
			if not ok_complete:
				return api_error(
					complete_message,
					error_code="STAGE_NOT_ASSIGNED",
					http_status=status.HTTP_403_FORBIDDEN,
				)
			_append_audit_log(
				app,
				action="staff_stage_completed",
				actor=f"staff:{request.user.username}",
				metadata={"stage": stage_to_complete},
			)
			updated_fields.append("audit_logs")
			task_types = STAGE_TASK_TYPES.get(stage_to_complete, ())
			if task_types:
				_complete_open_tasks_matching(
					app,
					reason=f"Stage marked complete by {request.user.username}.",
					task_types=list(task_types),
				)

		if is_evisa_case and (
			"flagged_documents" in request.data
			or (
				"stage" in request.data
				and ApplicationListCreateAPIView.normalize_kanban_stage(request.data.get("stage", "")) == "DOCUMENT_UPLOAD_PENDING"
			)
		):
			_append_audit_log(
				app,
				action="correction_requested_by_admin",
				actor=f"staff:{request.user.username}",
				metadata={
					"notes": str(request.data.get("notes", app.notes or "")).strip(),
					"flagged_documents": _normalize_flagged_documents(app),
				},
			)
			updated_fields.append("audit_logs")

		if len(updated_fields) == 1:
			# Nothing besides updated_at — treat as a no-op, not a client error.
			response_data = ApplicationSerializer(app).data
			response_data["stage"] = ApplicationListCreateAPIView.resolve_kanban_stage_for_app(app)
			return api_success("No changes applied.", response_data)

		with transaction.atomic():
			app.save(update_fields=list(dict.fromkeys(updated_fields)))
			stage_after = (app.current_stage or "").strip().lower()
			status_after = (app.application_status or "").strip().lower()
			if stage_before != stage_after or status_before != status_after:
				_append_audit_log(
					app,
					action="admin_stage_update",
					actor=f"staff:{request.user.username}",
					metadata={
						"from_stage": stage_before,
						"to_stage": stage_after,
						"from_status": status_before,
						"to_status": status_after,
						"auto_advanced": bool(request.data.get("auto_advanced", False)),
					},
				)
				app.save(update_fields=["audit_logs", "updated_at"])

			if status_after == "paid" or stage_after == "paid":
				notify_lead_converted(application=app, processed_by=request.user)
				_send_payment_confirmed_upload_email(app)
				_ensure_payment_confirmed_processing_task(app)

			if stage_after == "submitted":
				_send_submitted_confirmation_email(app)

			if stage_after == "correction_requested":
				_send_correction_requested_email(app, reminder_hours=0)
				_ensure_correction_reminder_tasks(app)

			if status_after in {"approved", "completed"} or stage_after in {"decision_received", "closed"}:
				_send_final_download_email(app)

			if stage_after == "in_preparation":
				log_staff_performance_action(
					staff=request.user,
					application_id=app.id,
					action_type="form_fill",
					was_accurate=True,
					completed_at=timezone.now(),
				)

			if stage_after == "submitted":
				log_staff_performance_action(
					staff=request.user,
					application_id=app.id,
					action_type="submission",
					was_accurate=True,
					completed_at=timezone.now(),
				)

			if stage_after == "correction_requested" and correction_cause == "staff_error":
				mark_previous_actions_inaccurate_for_staff_error(
					application_id=app.id,
					staff=request.user,
					action_types=("audit", "form_fill"),
				)
				log_staff_performance_action(
					staff=request.user,
					application_id=app.id,
					action_type="correction",
					was_accurate=False,
					completed_at=timezone.now(),
					correction_cause="staff_error",
				)

		# Keep Workload / My Cases in sync when Pipeline stage moves (incl. Delivered).
		try:
			from core.services.task_completion_service import sync_workload_tasks_for_stage

			kanban_after = (
				ApplicationListCreateAPIView.normalize_persisted_kanban_stage(getattr(app, "kanban_stage", "") or "")
				or ApplicationListCreateAPIView.resolve_kanban_stage_for_app(app)
			)
			sync_workload_tasks_for_stage(
				app,
				stage_after=stage_after,
				status_after=status_after,
				kanban_stage=kanban_after,
				actor=request.user if isinstance(request.user, StaffUser) else None,
			)
		except Exception:
			logger.exception("sync_workload_tasks_for_stage failed for application %s", app.id)

		response_data = ApplicationSerializer(app).data
		response_data["stage"] = requested_stage if "stage" in request.data else ApplicationListCreateAPIView.resolve_kanban_stage_for_app(app)
		return api_success("Application stage updated successfully.", response_data)


class AdminApplicationReopenAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated]

	@transaction.atomic
	def post(self, request, application_id):
		if not isinstance(request.user, StaffUser) and not getattr(request.user, "is_staff", False):
			return api_error("Access denied for your role", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

		app = Application.objects.filter(id=application_id).select_related("service", "user").first()
		if not app:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		denied = _deny_if_staff_lacks_application_access(request.user, app)
		if denied:
			return denied

		app.audit_result = "pending"
		app.current_stage = "docs_received"
		app.application_status = "under_review"
		app.kanban_stage = None
		app.save(update_fields=["audit_result", "current_stage", "application_status", "kanban_stage", "updated_at"])

		_log_staff_audit_action(
			staff_user=request.user if isinstance(request.user, StaffUser) else None,
			action="reopen_application",
			target=f"reference:{app.reference_number}",
			ip_address=_get_client_ip(request),
		)

		latest_audit = app.audit_reports.order_by("-created_at").first()
		if latest_audit:
			latest_audit.audit_status = "in_progress"
			latest_audit.save(update_fields=["audit_status", "updated_at"])

		response_data = ApplicationSerializer(app).data
		response_data["stage"] = ApplicationListCreateAPIView.resolve_kanban_stage_for_app(app)
		response_data["latest_audit_findings"] = _latest_audit_findings_payload(app)
		return api_success("Application reopened for audit review.", response_data)


class AdminApplicationNotesAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated]

	def patch(self, request, application_id):
		if not isinstance(request.user, StaffUser) and not getattr(request.user, "is_staff", False):
			return api_error("Access denied for your role", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

		application = Application.objects.filter(id=application_id).select_related("service", "user").first()
		if not application:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		denied = _deny_if_staff_lacks_application_access(request.user, application)
		if denied:
			return denied
		if application.audit_result != "green":
			return api_error(
				"Full service payment is only available after the document check is approved.",
				error_code="AUDIT_NOT_APPROVED",
				http_status=status.HTTP_400_BAD_REQUEST,
			)
		if (application.application_status or "").strip().lower() == "rejected" or (application.current_stage or "").strip().lower() == "closed":
			return api_error("Rejected applications cannot proceed to payment.", error_code="CASE_REJECTED", http_status=status.HTTP_400_BAD_REQUEST)

		notes = str(request.data.get("notes", "")).strip()
		from core.utils.customer_name import merge_notes_preserving_applicant

		application.notes = merge_notes_preserving_applicant(application.notes, notes)
		application.save(update_fields=["notes", "updated_at"])

		_log_staff_audit_action(
			staff_user=request.user if isinstance(request.user, StaffUser) else None,
			action="updated_application_notes",
			target=f"reference:{application.reference_number}",
			ip_address=_get_client_ip(request),
		)

		response_data = ApplicationSerializer(application).data
		response_data["stage"] = ApplicationListCreateAPIView.resolve_kanban_stage_for_app(application)
		response_data["latest_audit_findings"] = _latest_audit_findings_payload(application)
		return api_success("Application notes updated successfully.", response_data)


def _serialize_staff_internal_message(message):
	application = message.application
	customer_name = ""
	if application and application.user_id:
		user = application.user
		customer_name = f"{user.first_name or ''} {user.last_name or ''}".strip() or user.email or ""
	return {
		"id": message.id,
		"application_id": message.application_id,
		"application_reference": application.reference_number if application else "",
		"customer_name": customer_name,
		"sender_id": message.sender_id,
		"sender_name": message.sender.full_name if message.sender else "Unknown",
		"recipient_id": message.recipient_id,
		"recipient_name": message.recipient.full_name if message.recipient else "All team",
		"message_text": message.message_text,
		"created_at": message.created_at.isoformat() if message.created_at else None,
	}


def _staff_internal_messages_queryset_for_user(staff_user):
	queryset = (
		StaffInternalMessage.objects
		.select_related("application", "application__user", "sender", "recipient")
		.order_by("-created_at")
	)
	if staff_is_case_manager(staff_user):
		return queryset
	# Line staff: only messages they sent/received, or team notes on cases they are assigned to.
	assigned_ids = assigned_application_ids_for_staff(staff_user)
	return queryset.filter(
		Q(recipient_id=staff_user.id)
		| Q(sender_id=staff_user.id)
		| (Q(recipient__isnull=True) & Q(application_id__in=assigned_ids))
	)


class AdminApplicationInternalMessagesAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated, StaffRolePermission]
	allowed_staff_roles = ["admin", "ops_manager", "case_processor", "reviewer", "support_agent"]

	def get(self, request, application_id):
		application = Application.objects.filter(id=application_id).first()
		if not application:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		denied = _deny_if_staff_lacks_application_access(request.user, application)
		if denied:
			return denied

		messages = _staff_internal_messages_queryset_for_user(request.user).filter(application_id=application_id)[:100]
		return api_success(
			"Internal messages retrieved successfully.",
			[_serialize_staff_internal_message(message) for message in messages],
		)

	def post(self, request, application_id):
		if not isinstance(request.user, StaffUser):
			return api_error("Access denied for your role", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

		application = Application.objects.filter(id=application_id).first()
		if not application:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		denied = _deny_if_staff_lacks_application_access(request.user, application)
		if denied:
			return denied

		message_text = str(request.data.get("message_text", "")).strip()
		if not message_text:
			return api_error("message_text is required.", error_code="VALIDATION_ERROR", http_status=status.HTTP_400_BAD_REQUEST)

		recipient_staff_id = request.data.get("recipient_staff_id")
		recipient = None
		if recipient_staff_id not in (None, "", "all", "team"):
			try:
				recipient_id = int(recipient_staff_id)
			except (TypeError, ValueError):
				return api_error("recipient_staff_id must be a valid staff id.", error_code="VALIDATION_ERROR", http_status=status.HTTP_400_BAD_REQUEST)
			recipient = StaffUser.objects.filter(id=recipient_id, is_active=True).first()
			if not recipient:
				return api_error("Recipient staff member not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		message = StaffInternalMessage.objects.create(
			application=application,
			sender=request.user,
			recipient=recipient,
			message_text=message_text,
		)
		message = (
			StaffInternalMessage.objects
			.select_related("application", "application__user", "sender", "recipient")
			.filter(id=message.id)
			.first()
		)
		return api_success("Internal message sent successfully.", _serialize_staff_internal_message(message))


class AdminInternalMessagesFeedAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated, StaffRolePermission]
	allowed_staff_roles = ["admin", "ops_manager", "case_processor", "reviewer", "support_agent"]

	def get(self, request):
		try:
			limit = min(max(int(request.query_params.get("limit", 30)), 1), 100)
		except (TypeError, ValueError):
			limit = 30

		messages = _staff_internal_messages_queryset_for_user(request.user)[:limit]
		return api_success(
			"Internal messages feed retrieved successfully.",
			[_serialize_staff_internal_message(message) for message in messages],
		)


class AdminDocumentStatusAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated]

	def patch(self, request, document_id):
		if not isinstance(request.user, StaffUser) and not getattr(request.user, "is_staff", False):
			return api_error("Access denied for your role", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

		document = Document.objects.select_related("application").filter(id=document_id).first()
		if not document:
			return api_error("Document not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		denied = _deny_if_staff_lacks_application_access(request.user, document.application)
		if denied:
			return denied

		verification_status = str(request.data.get("verification_status", "")).strip().lower()
		verification_notes = str(request.data.get("verification_notes", "")).strip()

		if verification_status not in {"approved", "rejected", "needs_correction"}:
			return api_error(
				"verification_status must be approved, rejected, or needs_correction.",
				error_code="VALIDATION_ERROR",
			)

		document.verification_status = verification_status
		document.verification_notes = verification_notes
		document.verified_date = timezone.now()
		document.save(update_fields=["verification_status", "verification_notes", "verified_date", "updated_at"])

		_log_staff_audit_action(
			staff_user=request.user if isinstance(request.user, StaffUser) else None,
			action="updated_document_status",
			target=f"reference:{document.application.reference_number}|document:{document.id}|status:{verification_status}",
			ip_address=_get_client_ip(request),
		)

		if isinstance(request.user, StaffUser):
			log_staff_performance_action(
				staff=request.user,
				application_id=document.application_id,
				action_type="document_review",
				was_accurate=(verification_status == "approved"),
				completed_at=timezone.now(),
			)

		return api_success("Document status updated successfully.", DocumentSerializer(document).data)


class AdminApplicationReminderAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated]

	def post(self, request, application_id):
		if not isinstance(request.user, StaffUser) and not getattr(request.user, "is_staff", False):
			return api_error("Access denied for your role", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

		application = Application.objects.filter(id=application_id).select_related("service", "user").first()
		if not application:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		denied = _deny_if_staff_lacks_application_access(request.user, application)
		if denied:
			return denied

		reminder_type = str(request.data.get("type", "")).strip().lower()
		if reminder_type == "payment":
			_send_payment_reminder_email(application)
			action_label = "payment reminder"
		elif reminder_type == "upload":
			_send_upload_reminder_email(application)
			action_label = "upload reminder"
		else:
			return api_error("type must be payment or upload.", error_code="VALIDATION_ERROR")

		_log_staff_audit_action(
			staff_user=request.user if isinstance(request.user, StaffUser) else None,
			action="sent_customer_reminder",
			target=f"reference:{application.reference_number}|type:{reminder_type}",
			ip_address=_get_client_ip(request),
		)

		return api_success(f"{action_label.title()} sent successfully.", {"reference_number": application.reference_number, "type": reminder_type})


class AdminPaymentReminderSendAPIView(APIView):
	"""Send a payment reminder for a single application and log it."""
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated]

	def post(self, request, application_id):
		if not isinstance(request.user, StaffUser) and not getattr(request.user, "is_staff", False):
			return api_error("Access denied for your role", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

		application = Application.objects.filter(id=application_id).select_related("service", "user").first()
		if not application:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		denied = _deny_if_staff_lacks_application_access(request.user, application)
		if denied:
			return denied

		data = request.data if isinstance(request.data, dict) else {}
		channel = str(data.get("channel", "email")).strip().lower()
		if channel not in ("email", "sms", "whatsapp"):
			channel = "email"
		message = str(data.get("message", "")).strip()

		# Currently only email is integrated
		sent_success = True
		delivery_warning = None
		if channel == "email":
			try:
				delivered = _send_payment_reminder_email(application, custom_message=message)
				if not delivered:
					sent_success = False
					delivery_warning = "Payment reminder recorded, but email could not be delivered (please check SMTP mailbox credentials in Settings -> Email)."
			except Exception as exc:
				sent_success = False
				delivery_warning = f"Email delivery error: {exc}"

		from core.models import PaymentReminderLog
		staff_user = request.user if isinstance(request.user, StaffUser) else None
		log_entry = PaymentReminderLog.objects.create(
			application=application,
			channel=channel,
			message=message,
			sent_by=staff_user,
		)

		_log_staff_audit_action(
			staff_user=staff_user,
			action="sent_payment_reminder",
			target=f"reference:{application.reference_number}|channel:{channel}",
			ip_address=_get_client_ip(request),
		)

		msg = "Payment reminder sent successfully." if sent_success else (delivery_warning or "Payment reminder recorded.")
		return api_success(msg, {
			"id": log_entry.id,
			"application_id": application.id,
			"reference_number": application.reference_number,
			"channel": log_entry.channel,
			"sent_at": log_entry.sent_at.isoformat() if log_entry.sent_at else None,
			"sent_by": staff_user.username if staff_user else None,
			"email_delivered": sent_success,
			"delivery_warning": delivery_warning,
		})


class AdminPaymentReminderBulkSendAPIView(APIView):
	"""Send payment reminders to multiple applications at once (max 50)."""
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated]

	def post(self, request):
		if not isinstance(request.user, StaffUser) and not getattr(request.user, "is_staff", False):
			return api_error("Access denied for your role", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

		data = request.data if isinstance(request.data, dict) else {}
		application_ids = data.get("application_ids", [])
		if not isinstance(application_ids, list) or not application_ids:
			return api_error("application_ids must be a non-empty list.", error_code="VALIDATION_ERROR")
		if len(application_ids) > 50:
			return api_error("Maximum 50 applications per bulk send.", error_code="VALIDATION_ERROR")

		channel = str(data.get("channel", "email")).strip().lower()
		if channel not in ("email", "sms", "whatsapp"):
			channel = "email"
		message = str(data.get("message", "")).strip()

		applications = list(
			Application.objects.filter(id__in=application_ids).select_related("service", "user")
		)

		from core.models import PaymentReminderLog
		staff_user = request.user if isinstance(request.user, StaffUser) else None
		sent_count = 0
		failed_count = 0
		logs = []

		for application in applications:
			try:
				delivered = True
				if channel == "email":
					delivered = _send_payment_reminder_email(application, custom_message=message)

				log_entry = PaymentReminderLog.objects.create(
					application=application,
					channel=channel,
					message=message,
					sent_by=staff_user,
				)
				logs.append({
					"id": log_entry.id,
					"application_id": application.id,
					"reference_number": application.reference_number,
					"channel": log_entry.channel,
					"sent_at": log_entry.sent_at.isoformat() if log_entry.sent_at else None,
				})
				if delivered:
					sent_count += 1
				else:
					failed_count += 1
			except Exception:
				failed_count += 1

		if sent_count > 0:
			_log_staff_audit_action(
				staff_user=staff_user,
				action="sent_bulk_payment_reminders",
				target=f"count:{sent_count}|channel:{channel}",
				ip_address=_get_client_ip(request),
			)

		return api_success(f"Bulk reminders: {sent_count} delivered, {failed_count} unreached.", {
			"sent_count": sent_count,
			"failed_count": failed_count,
			"logs": logs,
		})


class AdminPaymentReminderLogsAPIView(APIView):
	"""Fetch the latest payment reminder log for each given application."""
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated]

	def get(self, request):
		if not isinstance(request.user, StaffUser) and not getattr(request.user, "is_staff", False):
			return api_error("Access denied for your role", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

		raw_ids = str(request.query_params.get("application_ids", "")).strip()
		if not raw_ids:
			return api_success("No application IDs provided.", {"logs": {}})

		try:
			app_ids = [int(x.strip()) for x in raw_ids.split(",") if x.strip()]
		except (ValueError, TypeError):
			return api_error("application_ids must be comma-separated integers.", error_code="VALIDATION_ERROR")

		if len(app_ids) > 200:
			app_ids = app_ids[:200]

		from core.models import PaymentReminderLog
		from django.db.models import Max, Subquery, OuterRef

		latest_ids = (
			PaymentReminderLog.objects
			.filter(application_id__in=app_ids)
			.values("application_id")
			.annotate(latest_id=Max("id"))
			.values_list("latest_id", flat=True)
		)
		latest_logs = PaymentReminderLog.objects.filter(id__in=Subquery(latest_ids) if hasattr(latest_ids, 'query') else latest_ids).select_related("sent_by")

		logs_map = {}
		for log in latest_logs:
			logs_map[str(log.application_id)] = {
				"id": log.id,
				"application_id": log.application_id,
				"channel": log.channel,
				"message": log.message[:200] if log.message else "",
				"sent_at": log.sent_at.isoformat() if log.sent_at else None,
				"sent_by": log.sent_by.username if log.sent_by else None,
			}

		return api_success("Reminder logs fetched.", {"logs": logs_map})


class AdminApplicationMessageAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated]

	def post(self, request, application_id):
		if not isinstance(request.user, StaffUser) and not getattr(request.user, "is_staff", False):
			return api_error("Access denied for your role", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

		application = Application.objects.filter(id=application_id).select_related("service", "user").first()
		if not application:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		denied = _deny_if_staff_lacks_application_access(request.user, application)
		if denied:
			return denied

		subject = str(request.data.get("subject", "")).strip() or f"FlyOCI update for {application.reference_number}"
		description = str(request.data.get("description", "")).strip()
		if not description:
			return api_error("description is required.", error_code="VALIDATION_ERROR")

		_send_application_email(
			application,
			subject=subject,
			message=description,
			html_message=_render_email_html(
				title=subject,
				body_html=f"<p>{description.replace(chr(10), '<br/>')}</p>",
			),
		)

		_append_audit_log(
			application,
			action="admin_customer_message",
			actor=f"staff:{request.user.username if isinstance(request.user, StaffUser) else 'unknown'}",
			metadata={
				"subject": subject,
				"description": description,
			},
		)
		# Also store in the shared thread so Messages tab + customer dashboard stay in sync.
		message_id = str(uuid4())
		_append_audit_log(
			application,
			action="application_message",
			actor=f"staff:{request.user.username if isinstance(request.user, StaffUser) else 'unknown'}",
			metadata={
				"message_id": message_id,
				"thread_id": f"application-{application.id}",
				"sender": "team",
				"message_body": description,
				"subject": subject,
				"is_read": False,
				"read_by_staff_ids": [],
			},
		)
		application.save(update_fields=["audit_logs", "updated_at"])

		_log_staff_audit_action(
			staff_user=request.user if isinstance(request.user, StaffUser) else None,
			action="sent_customer_message",
			target=f"reference:{application.reference_number}",
			ip_address=_get_client_ip(request),
		)

		return api_success(
			"Message sent to customer successfully.",
			{"reference_number": application.reference_number, "subject": subject},
		)


class ApplicationMessageSendAPIView(APIView):
	authentication_classes = [FlexibleApplicationJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated]

	def post(self, request, application_id):
		message_body = str(request.data.get("message_body", "")).strip()
		if not message_body:
			return api_error("message_body is required.", error_code="VALIDATION_ERROR")

		is_staff = isinstance(getattr(request, "user", None), StaffUser)
		if is_staff:
			application = Application.objects.filter(id=application_id).first()
			if not application:
				return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
			denied = _deny_if_staff_lacks_application_access(request.user, application)
			if denied:
				return denied

			message_id = str(uuid4())
			thread_id = str(request.data.get("thread_id") or f"application-{application.id}").strip()
			_append_audit_log(
				application,
				action="application_message",
				actor=f"staff:{request.user.username}",
				metadata={
					"message_id": message_id,
					"thread_id": thread_id,
					"sender": "team",
					"message_body": message_body,
					"is_read": False,
					"read_by_staff_ids": [],
				},
			)
			application.save(update_fields=["audit_logs", "updated_at"])

			_log_staff_audit_action(
				staff_user=request.user,
				action="application_message_sent",
				target=f"application_id:{application.id}|message_id:{message_id}",
				ip_address=_get_client_ip(request),
			)
		else:
			core_user = get_or_create_core_user(request.user)
			application = Application.objects.filter(customer_application_q(core_user), id=application_id).first()
			if not application:
				return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

			thread_id = str(request.data.get("thread_id") or f"application-{application.id}").strip()
			message_id = _record_customer_application_message(
				application,
				actor=f"customer:{core_user.email or core_user.id}",
				message_body=message_body,
				subject=str(request.data.get("subject") or "").strip(),
			)
			if not message_id:
				message_id = str(uuid4())
			application.save(update_fields=["notes", "audit_logs", "updated_at"])

		return api_success(
			"Message sent successfully.",
			{
				"message_id": message_id,
				"thread_id": thread_id,
				"message_body": message_body,
			},
			http_status=status.HTTP_201_CREATED,
		)


class ApplicationMessagesListAPIView(APIView):
	authentication_classes = [FlexibleApplicationJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated]

	def get(self, request, application_id):
		is_staff = isinstance(getattr(request, "user", None), StaffUser)
		if is_staff:
			application = Application.objects.filter(id=application_id).first()
			if not application:
				return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
			denied = _deny_if_staff_lacks_application_access(request.user, application)
			if denied:
				return denied
		else:
			core_user = get_or_create_core_user(request.user)
			application = Application.objects.filter(customer_application_q(core_user), id=application_id).first()
			if not application:
				return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		audit_logs = application.audit_logs if isinstance(getattr(application, "audit_logs", []), list) else []
		messages: list[dict] = []
		seen_bodies: set[tuple[str, str, str]] = set()
		for index, log in enumerate(audit_logs):
			if not isinstance(log, dict):
				continue
			action = str(log.get("action") or "").strip().lower()
			metadata = log.get("metadata") if isinstance(log.get("metadata"), dict) else {}
			created_at = str(log.get("timestamp") or timezone.now().isoformat())

			if action == "application_message":
				message_body = str(metadata.get("message_body") or metadata.get("description") or "").strip()
				if not message_body:
					continue
				sender_raw = str(metadata.get("sender") or "").strip().lower()
				sender = "customer" if sender_raw == "customer" else "team"
				message_id = str(metadata.get("message_id") or f"application-message-{index}").strip()
			elif action == "admin_customer_message":
				message_body = str(metadata.get("description") or metadata.get("message") or "").strip()
				if not message_body:
					continue
				sender = "team"
				message_id = str(metadata.get("message_id") or f"admin-customer-message-{index}").strip()
			else:
				continue

			dedupe_key = (sender, message_body, created_at[:19])
			if dedupe_key in seen_bodies:
				continue
			seen_bodies.add(dedupe_key)

			messages.append(
				{
					"id": message_id,
					"sender": sender,
					"message_body": message_body,
					"subject": str(
						metadata.get("subject")
						or ("Customer message" if sender == "customer" else "FlyOCI team message")
					).strip(),
					"type": "text",
					"created_at": created_at,
					"is_read": bool(metadata.get("is_read", False)) if sender == "customer" else True,
				}
			)

		messages.sort(key=lambda item: item.get("created_at") or "")
		unread_count = sum(
			1 for item in messages
			if item.get("sender") == "customer" and not bool(item.get("is_read"))
		)

		payload = {
			"threads": [
				{
					"id": f"application-{application.id}",
					"subject": f"Application {application.reference_number}",
					"unread": unread_count > 0,
					"latest_message_preview": (messages[-1]["message_body"][:160] if messages else ""),
					"latest_message_at": (messages[-1]["created_at"] if messages else timezone.now().isoformat()),
					"messages": messages,
				}
			],
			"unread_count": unread_count,
		}

		if is_staff:
			_log_staff_audit_action(
				staff_user=request.user,
				action="application_messages_listed",
				target=f"application_id:{application.id}",
				ip_address=_get_client_ip(request),
			)

		return api_success("Application messages fetched successfully.", payload)

	def post(self, request, application_id):
		return ApplicationMessageSendAPIView().post(request, application_id)


class ApplicationMessageMarkReadAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated]

	def put(self, request, application_id, msg_id):
		if not isinstance(getattr(request, "user", None), StaffUser):
			return api_error("Access denied for your role", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

		application = Application.objects.filter(id=application_id).first()
		if not application:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		denied = _deny_if_staff_lacks_application_access(request.user, application)
		if denied:
			return denied

		audit_logs = application.audit_logs if isinstance(getattr(application, "audit_logs", []), list) else []
		updated = False
		for log in audit_logs:
			if not isinstance(log, dict):
				continue
			if str(log.get("action") or "").strip().lower() != "application_message":
				continue
			metadata = log.get("metadata") if isinstance(log.get("metadata"), dict) else None
			if not isinstance(metadata, dict):
				continue
			if str(metadata.get("message_id") or "").strip() != str(msg_id).strip():
				continue
			metadata["is_read"] = True
			read_by = metadata.get("read_by_staff_ids") if isinstance(metadata.get("read_by_staff_ids"), list) else []
			if request.user.id not in read_by:
				read_by.append(request.user.id)
			metadata["read_by_staff_ids"] = read_by
			updated = True
			break

		if not updated:
			return api_error("Message not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		application.audit_logs = audit_logs
		application.save(update_fields=["audit_logs", "updated_at"])

		_log_staff_audit_action(
			staff_user=request.user,
			action="application_message_marked_read",
			target=f"application_id:{application.id}|message_id:{msg_id}",
			ip_address=_get_client_ip(request),
		)

		return api_success("Message marked as read.", {"message_id": str(msg_id), "is_read": True})

	def patch(self, request, application_id, msg_id):
		return self.put(request, application_id, msg_id)


class ApplicationDocumentsAPIView(APIView):
	authentication_classes = [FlexibleApplicationJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated]

	def get_application(self, request, reference_number):
		if isinstance(request.user, StaffUser):
			app = Application.objects.filter(reference_number=reference_number).first()
			if app is None or not staff_can_access_application(request.user, app):
				return None
			return app

		core_user = get_or_create_core_user(request.user)
		return Application.objects.filter(customer_application_q(core_user), reference_number=reference_number).first()

	def get(self, request, reference_number):
		app = self.get_application(request, reference_number)
		if not app:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		latest_doc_id_per_type = Document.objects.filter(
			application=app,
			document_type=OuterRef("document_type"),
		).order_by("-created_at", "-id").values("id")[:1]

		docs = (
			Document.objects.filter(application=app)
			.filter(id=Subquery(latest_doc_id_per_type))
			.order_by("-created_at", "-id")
		)
		doc_ids = [document.id for document in docs]
		latest_audit = app.audit_reports.order_by("-created_at").first()
		latest_finding_by_doc_id = {}
		if latest_audit and doc_ids:
			findings = AuditFinding.objects.filter(audit_report=latest_audit, document_id__in=doc_ids).select_related("document").order_by("-created_at")
			for finding in findings:
				if finding.document_id and finding.document_id not in latest_finding_by_doc_id:
					latest_finding_by_doc_id[finding.document_id] = finding

		payload = []
		for document in docs:
			serialized = _serialize_document_for_response(request, document)
			latest_finding = latest_finding_by_doc_id.get(document.id)
			serialized["finding_type"] = latest_finding.finding_type if latest_finding else ""
			serialized["required_action"] = latest_finding.required_action if latest_finding else ""
			serialized["priority"] = latest_finding.priority if latest_finding else ""
			payload.append(serialized)
		return api_success("Documents fetched successfully.", payload)

	def post(self, request, reference_number):
		app = self.get_application(request, reference_number)
		if not app:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		serializer = DocumentSerializer(data=request.data)
		if not serializer.is_valid():
			return api_error(serializer.errors, error_code="VALIDATION_ERROR")

		document = serializer.save(application=app)
		uploaded_file = request.FILES.get("file")
		if uploaded_file:
			_create_document_quality_warning(app, document, _run_document_quality_checks(uploaded_file))
		from core.tasks import notify_document_upload_task
		user_full_name = f"{app.user.first_name} {app.user.last_name}".strip() or app.user.email
		notify_document_upload_task.delay(
			application_id=app.id,
			document_id=document.id,
			document_type=document.document_type,
			user_name=user_full_name,
			file_number=app.file_number or app.reference_number,
		)
		_ensure_review_task_and_ops_notification(app)
		return api_success(
			"Document uploaded successfully.",
			_serialize_document_for_response(request, document),
			http_status=status.HTTP_201_CREATED,
		)


class ApplicationResubmitForReviewAPIView(APIView):
	authentication_classes = [FlexibleApplicationJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated]

	@transaction.atomic
	def post(self, request, reference_number):
		core_user = get_or_create_core_user(request.user)
		app = Application.objects.filter(customer_application_q(core_user), reference_number=reference_number).select_related("service").first()
		if not app:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		if app.current_stage != "correction_requested":
			return api_error(
				"Application is not in correction requested state.",
				error_code="INVALID_STAGE",
				http_status=status.HTTP_400_BAD_REQUEST,
			)

		all_reuploaded, uploaded_documents, missing_documents = _all_flagged_documents_reuploaded(app)
		if not all_reuploaded:
			return api_error(
				{
					"message": "All flagged documents must be re-uploaded before resubmission.",
					"missing_documents": missing_documents,
				},
				error_code="MISSING_REUPLOADS",
				http_status=status.HTTP_400_BAD_REQUEST,
			)

		app.current_stage = "audit_pending"
		app.application_status = "reuploaded_pending_review"
		app.audit_result = "pending"
		app.correction_resubmitted_at = timezone.now()
		app.kanban_stage = None
		_append_audit_log(
			app,
			action="resubmitted_for_review",
			actor=f"customer:{core_user.email or core_user.id}",
			metadata={"uploaded_documents": uploaded_documents},
		)
		app.save(
			update_fields=[
				"current_stage",
				"application_status",
				"audit_result",
				"correction_resubmitted_at",
				"kanban_stage",
				"audit_logs",
				"updated_at",
			]
		)

		_cancel_open_correction_followup_tasks(
			app,
			reason="Auto-cancelled: customer re-uploaded documents.",
		)

		_notify_staff_docs_reuploaded(app)
		_ensure_review_task_and_ops_notification(app)

		response_data = ApplicationSerializer(app).data
		response_data["stage"] = ApplicationListCreateAPIView.resolve_kanban_stage_for_app(app)
		response_data["latest_audit_findings"] = _latest_audit_findings_payload(app)
		response_data["flagged_documents"] = [*uploaded_documents, *missing_documents]
		response_data["unified_status"] = _resolve_unified_status(app)
		return api_success("Application resubmitted for review successfully.", response_data)


class DocumentFileAccessAPIView(APIView):
	authentication_classes = [FlexibleApplicationJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated]

	def get(self, request, document_id):
		document = Document.objects.select_related("application", "application__user").filter(id=document_id).first()
		if not document:
			return api_error("Document not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		if not isinstance(request.user, StaffUser):
			core_user = get_or_create_core_user(request.user)
			if document.application.user_id != core_user.id:
				return api_error("You do not have access to this document.", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)
		else:
			# Case-working roles need view/download for My Cases and pipeline work.
			allowed_staff_roles = {"admin", "ops_manager", "case_processor", "reviewer", "support_agent"}
			if request.user.role not in allowed_staff_roles:
				return api_error("Your role does not have download permission.", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)
			denied = _deny_if_staff_lacks_application_access(request.user, document.application)
			if denied:
				return denied
			download = request.query_params.get("download", "0") == "1"
			if download and request.user.role == "admin":
				if not has_sensitive_action_confirmation(staff_user=request.user, action_type="SENSITIVE_ACTION"):
					return api_error("Sensitive action OTP required.", error_code="SENSITIVE_OTP_REQUIRED", http_status=status.HTTP_403_FORBIDDEN)
				consume_sensitive_action_confirmation(staff_user=request.user, action_type="SENSITIVE_ACTION")

		full_path = _resolve_document_full_path(document.file_path)
		if not full_path or not full_path.exists() or not full_path.is_file():
			return api_error("Document file not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		try:
			file_bytes = full_path.read_bytes()
			if document.is_encrypted:
				algo = (document.encryption_algorithm or "").strip()
				if algo == "Fernet":
					from core.encryption import decrypt_file

					file_bytes = decrypt_file(file_bytes)
				else:
					file_bytes = _decrypt_bytes_aes256(file_bytes)
		except Exception:
			return api_error("Unable to access document file.", error_code="FILE_ACCESS_ERROR", http_status=status.HTTP_500_INTERNAL_SERVER_ERROR)

		content_type = (document.mime_type or "").strip() or "application/octet-stream"
		filename = (document.original_filename or document.stored_filename or f"document-{document.id}").strip()
		download = request.query_params.get("download", "0") == "1"
		disposition = "attachment" if download else "inline"

		response = HttpResponse(file_bytes, content_type=content_type)
		response["Content-Disposition"] = f"{disposition}; filename*=UTF-8''{quote(filename)}"
		return response


class AuditCreateAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	def post(self, request):
		core_user = get_or_create_core_user(request.user)
		reference_number = request.data.get("reference_number")
		if not reference_number:
			return api_error("reference_number is required.", error_code="VALIDATION_ERROR")

		app = Application.objects.filter(customer_application_q(core_user), reference_number=reference_number).first()
		if not app:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		serializer = AuditReportSerializer(data=request.data)
		if not serializer.is_valid():
			return api_error(serializer.errors, error_code="VALIDATION_ERROR")

		audit = serializer.save(
			application=app,
			audit_fee=serializer.validated_data.get("audit_fee", Decimal("15.00")),
			audit_status=serializer.validated_data.get("audit_status", "pending"),
		)
		return api_success("Audit created successfully.", AuditReportSerializer(audit).data, http_status=status.HTTP_201_CREATED)


class AuditDetailAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	def get(self, request, audit_id):
		core_user = get_or_create_core_user(request.user)
		audit = AuditReport.objects.filter(customer_application_related_q(core_user), id=audit_id).first()
		if not audit:
			return api_error("Audit not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		return api_success("Audit fetched successfully.", AuditReportSerializer(audit).data)


class AuditFindingsAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	def get(self, request, audit_id):
		core_user = get_or_create_core_user(request.user)
		audit = AuditReport.objects.filter(customer_application_related_q(core_user), id=audit_id).first()
		if not audit:
			return api_error("Audit not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		findings = audit.findings.all().order_by("-created_at")
		return api_success("Audit findings fetched successfully.", AuditFindingSerializer(findings, many=True).data)


class DocumentAuditStartAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	def post(self, request):
		core_user = get_or_create_core_user(request.user)
		application_id = request.data.get("application_id")
		reference_number = str(request.data.get("reference_number") or "").strip()
		if not application_id and not reference_number:
			return api_error(
				"application_id or reference_number is required.",
				error_code="VALIDATION_ERROR",
			)

		# Match other customer endpoints: owner OR payer who started a co-applicant case.
		queryset = Application.objects.select_related("service").filter(customer_application_q(core_user))
		application = None
		if application_id:
			application = queryset.filter(id=application_id).first()
		if not application and reference_number:
			application = queryset.filter(reference_number__iexact=reference_number).first()

		if not application:
			# Distinguish missing vs forbidden so the UI can recover cleanly.
			exists = False
			if application_id:
				exists = Application.objects.filter(id=application_id).exists()
			elif reference_number:
				exists = Application.objects.filter(reference_number__iexact=reference_number).exists()
			if exists:
				return api_error(
					"You do not have access to this application.",
					error_code="FORBIDDEN",
					http_status=status.HTTP_403_FORBIDDEN,
				)
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		answers = request.data.get("questionnaire_answers")
		if isinstance(answers, dict) and answers:
			from core.evisa import apply_questionnaire_travel_answers
			apply_questionnaire_travel_answers(application, answers)
			_save_questionnaire_answers(application, answers)

		application = _apply_audit_snapshot(application)
		audit_report = _get_audit_report(application)
		if not audit_report.audit_fee:
			audit_report.audit_fee = to_major_units(application.audit_fee_pence, _audit_currency())
			audit_report.save(update_fields=["audit_fee", "updated_at"])

		payload = DocumentAuditSerializer(audit_report).data
		payload["checklist_items"] = _build_audit_checklist(application, audit_report)
		return api_success("Audit started successfully.", payload, http_status=status.HTTP_201_CREATED)


class DocumentAuditUploadAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]
	parser_classes = [MultiPartParser, FormParser, JSONParser]

	def post(self, request):
		core_user = get_or_create_core_user(request.user)
		reference_number = request.data.get("reference_number", "").strip()
		requested_document_type = request.data.get("document_type", "")
		checklist_item_id = request.data.get("checklist_item_id", "")
		document_name = request.data.get("document_name", "").strip()
		uploaded_file = request.FILES.get("file")

		if not reference_number:
			return api_error("reference_number is required.", error_code="VALIDATION_ERROR")
		if not uploaded_file:
			return api_error("file is required.", error_code="VALIDATION_ERROR")

		application = Application.objects.filter(customer_application_q(core_user), reference_number=reference_number).first()
		if not application:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		# Block uploads only when application is already back in admin review.
		if application.application_status == "reuploaded_pending_review" and application.current_stage != "correction_requested":
			return api_error(
				"Your documents are under review. You cannot re-upload until the admin requests a new correction.",
				http_status=status.HTTP_400_BAD_REQUEST,
			)
		if application.current_stage == "correction_requested" and application.audit_result == "red":
			return api_error("This case is rejected. Please contact support to proceed.", error_code="CASE_REJECTED")

		document_type = _resolve_audit_upload_document_type(application, str(requested_document_type), str(checklist_item_id))

		document = _save_audit_document(application, uploaded_file, document_type, document_name)
		
		# Notify admin/staff of document upload
		from core.tasks import notify_document_upload_task
		user_full_name = f"{core_user.first_name} {core_user.last_name}".strip() or core_user.email
		file_number = application.file_number or application.reference_number
		notify_document_upload_task.delay(
			application_id=application.id,
			document_id=document.id,
			document_type=document.document_type,
			user_name=user_full_name,
			file_number=file_number,
		)
		
		quality_issues = _run_document_quality_checks(uploaded_file)
		_create_document_quality_warning(application, document, quality_issues)
		service_type = (
			getattr(getattr(application, "service", None), "service_type", "")
			or getattr(application, "service_type", "")
			or ""
		).strip().lower()
		is_evisa_case = service_type.startswith("evisa") or "evisa" in service_type

		if is_evisa_case and application.current_stage in {"correction_requested", "paid", "in_preparation", "docs_received"}:
			was_correction_stage = application.current_stage == "correction_requested"
			application.last_reuploaded_at = timezone.now()
			application.current_stage = "docs_received"
			application.application_status = "under_review"
			_append_audit_log(
				application,
				action="evisa_documents_uploaded",
				actor=f"customer:{core_user.email or core_user.id}",
				metadata={
					"document_type": document.document_type,
					"document_id": document.id,
				},
			)
			application.save(update_fields=["last_reuploaded_at", "current_stage", "application_status", "audit_logs", "updated_at"])
			if was_correction_stage:
				_cancel_open_correction_followup_tasks(
					application,
					reason="Auto-cancelled: customer re-uploaded documents.",
				)
		elif application.current_stage == "correction_requested" and application.audit_result == "amber":
			application.last_reuploaded_at = timezone.now()
			all_reuploaded, uploaded_documents, missing_documents = _all_flagged_documents_reuploaded(application)
			application.application_status = "reuploaded_pending_review" if all_reuploaded else "correction_requested"
			application.flagged_documents = [*uploaded_documents, *missing_documents]
			_append_audit_log(
				application,
				action="correction_document_uploaded",
				actor=f"customer:{core_user.email or core_user.id}",
				metadata={
					"document_type": document.document_type,
					"document_id": document.id,
					"all_flagged_reuploaded": all_reuploaded,
					"remaining_documents": missing_documents,
				},
			)
			application.save(update_fields=["last_reuploaded_at", "application_status", "flagged_documents", "audit_logs", "updated_at"])
			_cancel_open_correction_followup_tasks(
				application,
				reason="Auto-cancelled: customer re-uploaded documents.",
			)

		_ensure_review_task_and_ops_notification(application)

		return api_success(
			"Document uploaded successfully.",
			{
				"document": _serialize_document_for_response(request, document),
				"checklist_item": DocumentChecklistItemSerializer(
					{
						"id": document.id,
						"document_type": document.document_type,
						"document_name": document.document_name,
						"description": document.document_name,
						"common_mistakes": AUDIT_COMMON_MISTAKES.get(document.document_type, AUDIT_COMMON_MISTAKES["other"]),
						"required": True,
						"status": document.verification_status,
						"uploaded_file_name": document.original_filename,
						"file_path": _build_document_access_url(request, document.id, bool(document.file_path)),
						"finding_type": "",
						"priority": "",
						"verification_status": document.verification_status,
					}
				).data,
			},
			http_status=status.HTTP_201_CREATED,
		)


class DocumentAuditStatusAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	def get(self, request, audit_id):
		core_user = get_or_create_core_user(request.user)
		audit_report = AuditReport.objects.filter(customer_application_related_q(core_user), id=audit_id).select_related("application", "application__service").first()
		if not audit_report:
			return api_error("Audit not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		payload = DocumentAuditSerializer(audit_report).data
		payload["checklist_items"] = _build_audit_checklist(audit_report.application, audit_report)
		return api_success("Audit status fetched successfully.", payload)


class AuditPaymentCreateOrderAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	@transaction.atomic
	def post(self, request):
		core_user = get_or_create_core_user(request.user)
		serializer = AuditPaymentCreateOrderSerializer(data=request.data)
		if not serializer.is_valid():
			return api_error(serializer.errors, error_code="VALIDATION_ERROR")

		reference_number = serializer.validated_data["reference_number"]
		application = Application.objects.filter(customer_application_q(core_user), reference_number=reference_number).select_related("service").first()
		if not application:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		if application.audit_fee_paid:
			return api_error("Audit fee has already been paid.", error_code="ALREADY_PAID")

		application = _apply_audit_snapshot(application)
		audit_report = _get_audit_report(application)
		currency = _audit_currency()
		amount_minor = application.audit_fee_pence
		if not amount_minor:
			return api_error(
				"Early assessment is not currently offered.",
				error_code="ASSESSMENT_UNAVAILABLE",
				http_status=status.HTTP_400_BAD_REQUEST,
			)

		customer_notes = str(serializer.validated_data.get("notes", "")).strip()
		if customer_notes:
			_record_customer_application_message(
				application,
				actor=f"customer:{core_user.email or core_user.id}",
				message_body=customer_notes,
			)
			application.save(update_fields=["notes", "audit_logs", "updated_at"])

		order_data = None
		if application.audit_payment_order_id and application.audit_payment_status == "created":
			try:
				retrieved = retrieve_stripe_checkout_session(application.audit_payment_order_id)
				if retrieved.get("url"):
					order_data = {
						**retrieved,
						"amount": amount_minor,
						"currency": currency,
						"receipt": f"audit-{reference_number}",
					}
			except ValueError:
				order_data = None

		if not order_data:
			success_url, cancel_url = build_stripe_return_urls(
				"/dashboard/document-audit",
				reference_number=reference_number,
				extra_query={"resume": "1", "payment_kind": "audit"},
			)
			try:
				order_data = create_stripe_checkout_session(
					amount_minor=amount_minor,
					currency=currency,
					product_name="FlyOCI Assessment Fee",
					metadata={
						"reference_number": reference_number,
						"purpose": "document_audit",
					},
					success_url=success_url,
					cancel_url=cancel_url,
					customer_email=core_user.email or "",
				)
			except ValueError as exc:
				return api_error(str(exc), error_code="PAYMENT_PROVIDER_ERROR", http_status=status.HTTP_502_BAD_GATEWAY)

			application.audit_payment_order_id = order_data["id"]
			application.audit_payment_status = "created"
			application.save(update_fields=["audit_payment_order_id", "audit_payment_status", "updated_at"])

		response_data = {
			"order": order_data,
			"checkout_url": order_data.get("url"),
			"publishable_key": settings.STRIPE_PUBLISHABLE_KEY,
			"key_id": settings.STRIPE_PUBLISHABLE_KEY,
			"currency": currency,
			"amount_pence": amount_minor,
			"amount_major": str(to_major_units(amount_minor, currency)),
			"audit_fee_pence": application.audit_fee_pence,
			"audit_report_id": audit_report.id,
			"reference_number": reference_number,
		}
		return api_success("Audit payment order created successfully.", response_data, http_status=status.HTTP_201_CREATED)


class AuditPaymentVerifyAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	@transaction.atomic
	def post(self, request):
		core_user = get_or_create_core_user(request.user)
		serializer = AuditPaymentVerifySerializer(data=request.data)
		if not serializer.is_valid():
			return api_error(serializer.errors, error_code="VALIDATION_ERROR")

		validated_data = serializer.validated_data
		application = Application.objects.filter(customer_application_q(core_user), reference_number=validated_data["reference_number"]).select_related("service").first()
		if not application:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		stripe_session_id = validated_data["stripe_session_id"]
		try:
			payment_data = verify_stripe_checkout_session(
				stripe_session_id,
				expected_reference=validated_data["reference_number"],
				expected_purpose="document_audit",
			)
		except ValueError as exc:
			return api_error(str(exc), error_code="INVALID_SIGNATURE", http_status=status.HTTP_400_BAD_REQUEST)

		if application.audit_fee_paid and application.audit_payment_id == payment_data["payment_id"]:
			audit_report = _get_audit_report(application)
			payload = DocumentAuditSerializer(audit_report).data
			payload["checklist_items"] = _build_audit_checklist(application, audit_report)
			return api_success("Audit payment already verified.", payload)

		application = _apply_audit_snapshot(application)
		application.audit_fee_paid = True
		application.audit_fee_paid_at = timezone.now()
		application.audit_payment_id = payment_data["payment_id"]
		application.audit_payment_order_id = stripe_session_id
		application.audit_payment_status = "paid"
		application.audit_skipped = False
		application.audit_skip_disclaimer_accepted = False
		application.audit_skipped_at = None
		application.current_stage = "audit_pending"
		application.application_status = "audit_pending"
		_append_audit_log(
			application,
			action="audit_fee_paid",
			actor=f"customer:{core_user.email or core_user.id}",
		)
		application.save(
			update_fields=[
				"audit_fee_paid",
				"audit_fee_paid_at",
				"audit_payment_id",
				"audit_payment_status",
				"audit_skipped",
				"audit_skip_disclaimer_accepted",
				"audit_skipped_at",
				"current_stage",
				"application_status",
				"audit_logs",
				"updated_at",
			]
		)
		application = _apply_audit_snapshot(application)

		audit_report = _get_audit_report(application)
		audit_report.audit_status = "in_progress"
		audit_report.audit_date = timezone.now()
		audit_report.audit_fee = to_major_units(application.audit_fee_pence, _audit_currency())
		audit_report.save(update_fields=["audit_status", "audit_date", "audit_fee", "updated_at"])

		_send_step_confirmation_email(
			application,
			step_title="Assessment Payment Confirmed",
			step_body=(
				f"Your assessment fee payment for {_application_service_label(application)} is confirmed. "
				"Upload your documents next so our team can review them."
			),
			cta_label="Upload documents",
			cta_path=_build_service_upload_url(application),
			include_amount_due=True,
		)

		payload = DocumentAuditSerializer(audit_report).data
		payload["checklist_items"] = _build_audit_checklist(application, audit_report)
		return api_success("Audit payment verified successfully.", payload)


class AuditSkipAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	@transaction.atomic
	def post(self, request):
		core_user = get_or_create_core_user(request.user)
		serializer = AuditSkipSerializer(data=request.data)
		if not serializer.is_valid():
			return api_error(serializer.errors, error_code="VALIDATION_ERROR")

		reference_number = serializer.validated_data["reference_number"]
		application = Application.objects.filter(customer_application_q(core_user), reference_number=reference_number).select_related("service").first()
		if not application:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		if application.payment_confirmed or application.full_payment_status == "paid":
			return api_error("Full payment is already completed for this application.", error_code="ALREADY_PAID")
		if application.audit_fee_paid:
			return api_error("Audit is already paid for this application.", error_code="AUDIT_ALREADY_PAID")

		application = _apply_audit_snapshot(application)
		customer_notes = str(serializer.validated_data.get("notes", "")).strip()
		if customer_notes:
			_record_customer_application_message(
				application,
				actor=f"customer:{core_user.email or core_user.id}",
				message_body=customer_notes,
			)
		application.audit_skipped = True
		application.audit_skip_disclaimer_accepted = True
		application.audit_skipped_at = timezone.now()
		application.current_stage = "payment_pending"
		application.application_status = "payment_pending"
		_append_audit_log(
			application,
			action="audit_skipped",
			actor=f"customer:{core_user.email or core_user.id}",
		)
		application.save(
			update_fields=[
				"notes",
				"audit_skipped",
				"audit_skip_disclaimer_accepted",
				"audit_skipped_at",
				"current_stage",
				"application_status",
				"audit_logs",
				"updated_at",
			]
		)
		application = _apply_audit_snapshot(application)

		_send_step_confirmation_email(
			application,
			step_title="Assessment Skipped",
			step_body=(
				f"You chose to skip the document assessment for {_application_service_label(application)}. "
				"Please complete your service payment, then upload your documents."
			),
			cta_label="Continue to payment",
			cta_path=_build_service_upload_url(application),
		)

		return api_success("Audit skipped. Full payment can be made directly.", ApplicationSerializer(application).data)


class AuditResultAdminAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated]

	@transaction.atomic
	def post(self, request):
		if not isinstance(request.user, StaffUser) and not getattr(request.user, "is_staff", False):
			return api_error("Access denied for your role", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

		reference_number = request.data.get("reference_number", "").strip()
		audit_id = request.data.get("audit_id")
		audit_result = (request.data.get("audit_result") or "").strip().lower()
		overall_status = (request.data.get("overall_status") or "").strip().lower()
		auditor_notes = (request.data.get("auditor_notes") or "").strip()
		flagged_documents = request.data.get("flagged_documents") or []
		findings_payload = request.data.get("findings") or []
		correction_cause = (request.data.get("correction_cause") or "").strip().lower()

		if audit_result and audit_result not in {"green", "amber", "red"}:
			return api_error("audit_result must be green, amber, or red.", error_code="VALIDATION_ERROR")
		if overall_status and overall_status not in {"pass", "needs_correction", "incomplete"}:
			return api_error("overall_status must be pass, needs_correction, or incomplete.", error_code="VALIDATION_ERROR")
		if correction_cause and correction_cause not in {"staff_error", "customer_error"}:
			return api_error("correction_cause must be staff_error or customer_error.", error_code="VALIDATION_ERROR")

		queryset = AuditReport.objects.select_related("application", "application__service")
		if audit_id:
			audit_report = queryset.filter(id=audit_id).first()
		elif reference_number:
			audit_report = queryset.filter(application__reference_number=reference_number).order_by("-created_at").first()
		else:
			return api_error("audit_id or reference_number is required.", error_code="VALIDATION_ERROR")

		if not audit_report:
			return api_error("Audit not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		application = audit_report.application
		previous_stage = application.current_stage
		previous_status = application.application_status
		normalized_flagged_documents: list[dict] = []
		if isinstance(flagged_documents, list):
			for index, item in enumerate(flagged_documents):
				if isinstance(item, dict):
					normalized_flagged_documents.append(
						{
							"doc_id": str(item.get("doc_id") or item.get("document_type") or "").strip(),
							"doc_name": str(item.get("doc_name") or item.get("document_name") or "").strip(),
							"issue": str(item.get("issue") or item.get("issue_reason") or "").strip(),
							"required_action": str(item.get("required_action") or "").strip(),
							"status": "needs_fix",
						}
					)
				else:
					name_value = str(item).strip()
					if not name_value:
						continue
					normalized_flagged_documents.append(
						{
							"doc_id": f"flagged-{index + 1}",
							"doc_name": name_value,
							"issue": f"{name_value} requires correction.",
							"required_action": f"Review and correct {name_value}.",
							"status": "needs_fix",
						}
					)
		application.audit_result = audit_result or {
			"pass": "green",
			"needs_correction": "amber",
			"incomplete": "red",
		}.get(overall_status, application.audit_result)
		application.auditor_notes = auditor_notes
		# FLYOCI-FIX: BUG-REUPLOAD-4
		application.flagged_documents = normalized_flagged_documents
		if application.audit_result == "green":
			application.correction_requested_at = None
			application.completion_date = None
			# Staff confirm move to Assessment Completed — do not auto-advance to payment.
			if not (application.kanban_stage or "").strip():
				application.kanban_stage = None
		else:
			application.current_stage = "closed" if application.audit_result == "red" else "correction_requested"
			application.application_status = "rejected" if application.audit_result == "red" else "correction_requested"
			application.last_reuploaded_at = None
			application.completion_date = timezone.now() if application.audit_result == "red" else None
			application.correction_requested_at = timezone.now()
			application.kanban_stage = None
		_append_audit_log(
			application,
			action="audit_result_saved",
			actor=f"staff:{request.user.username if isinstance(request.user, StaffUser) else 'unknown'}",
			metadata={
				"audit_result": application.audit_result,
				"overall_status": overall_status,
				"flagged_count": len(normalized_flagged_documents),
			},
		)
		application.save(
			update_fields=[
				"audit_result",
				"auditor_notes",
				"flagged_documents",
				"correction_requested_at",
				"last_reuploaded_at",
				"completion_date",
				"current_stage",
				"application_status",
				"kanban_stage",
				"audit_logs",
				"updated_at",
			]
		)
		if isinstance(request.user, StaffUser) and (
			previous_stage != application.current_stage or previous_status != application.application_status
		):
			_log_staff_audit_action(
				staff_user=request.user,
				action="changed_status",
				target=(
					f"reference:{application.reference_number}|"
					f"stage:{previous_stage}->{application.current_stage}|"
					f"status:{previous_status}->{application.application_status}"
				),
				ip_address=_get_client_ip(request),
			)

		if isinstance(request.user, StaffUser):
			log_staff_performance_action(
				staff=request.user,
				application_id=application.id,
				action_type="audit",
				was_accurate=(application.audit_result == "green"),
				completed_at=timezone.now(),
			)

			if application.current_stage == "correction_requested" and correction_cause == "staff_error":
				mark_previous_actions_inaccurate_for_staff_error(
					application_id=application.id,
					staff=request.user,
					action_types=("audit", "form_fill"),
				)
				log_staff_performance_action(
					staff=request.user,
					application_id=application.id,
					action_type="correction",
					was_accurate=False,
					completed_at=timezone.now(),
					correction_cause="staff_error",
				)

			if application.current_stage == "correction_requested":
				_ensure_correction_reminder_tasks(application)

			try:
				from core.services.task_completion_service import (
					auto_complete_tasks_after_audit,
					sync_workload_tasks_for_stage,
				)

				auto_complete_tasks_after_audit(application, actor=request.user)
				sync_workload_tasks_for_stage(
					application,
					stage_after=application.current_stage or "",
					status_after=application.application_status or "",
					kanban_stage=application.kanban_stage,
					actor=request.user,
				)
			except Exception:
				logger.exception(
					"sync_workload_tasks_for_stage failed after audit result for %s",
					application.reference_number,
				)

		audit_report.audit_status = "completed"
		audit_report.overall_status = overall_status or {
			"green": "pass",
			"amber": "needs_correction",
			"red": "incomplete",
		}.get(application.audit_result, "incomplete")
		audit_report.audit_date = timezone.now()
		audit_report.auditor_notes = auditor_notes
		audit_report.audit_fee = to_major_units(application.audit_fee_pence or _audit_fee_pence(application.service), _audit_currency())
		audit_report.save(
			update_fields=["audit_status", "overall_status", "audit_date", "auditor_notes", "audit_fee", "updated_at"]
		)

		AuditFinding.objects.filter(audit_report=audit_report).delete()
		affected_documents: dict[int, dict[str, str]] = {}
		for finding_payload in findings_payload:
			if not isinstance(finding_payload, dict):
				continue
			document = None
			document_type = (finding_payload.get("document_type") or "").strip()
			document_name = (finding_payload.get("document_name") or "").strip()
			if document_type:
				document = application.documents.filter(document_type=document_type).order_by("-created_at").first()
			elif document_name:
				document = application.documents.filter(document_name__iexact=document_name).order_by("-created_at").first()

			if document:
				affected_documents[document.id] = {
					"issue_reason": (finding_payload.get("finding_description") or "").strip(),
					"required_action": (finding_payload.get("required_action") or "").strip(),
				}

			AuditFinding.objects.create(
				audit_report=audit_report,
				document=document,
				finding_type=(finding_payload.get("finding_type") or "fix").strip() or "fix",
				finding_description=(finding_payload.get("finding_description") or finding_payload.get("required_action") or document_name or "Document requires review.").strip(),
				required_action=(finding_payload.get("required_action") or finding_payload.get("finding_description") or "").strip(),
				priority=(finding_payload.get("priority") or "medium").strip() or "medium",
				resolved=bool(finding_payload.get("resolved", False)),
			)

		if not findings_payload and isinstance(flagged_documents, list):
			for document_name in flagged_documents:
				name_value = str(document_name).strip()
				if not name_value:
					continue
				document = application.documents.filter(document_name__iexact=name_value).order_by("-created_at").first()
				AuditFinding.objects.create(
					audit_report=audit_report,
					document=document,
					finding_type="fix",
					finding_description=f"{name_value} requires review.",
					required_action=f"Review and correct {name_value}.",
					priority="medium",
					resolved=False,
				)
				if document:
					affected_documents[document.id] = {
						"issue_reason": f"{name_value} requires review.",
						"required_action": f"Review and correct {name_value}.",
					}

		now = timezone.now()
		if application.audit_result == "green":
			application.documents.update(
				verification_status="approved",
				verification_notes="Approved in audit review.",
				issue_reason="",
				required_action="",
				issue_last_updated=now,
				verified_date=now,
			)
		elif application.audit_result == "amber":
			affected_ids = list(affected_documents.keys())
			application.documents.exclude(id__in=affected_ids).update(
				verification_status="approved",
				verification_notes="Approved in audit review.",
				issue_reason="",
				required_action="",
				issue_last_updated=now,
				verified_date=now,
			)
			for doc_id, issue_payload in affected_documents.items():
				Document.objects.filter(id=doc_id, application=application).update(
					verification_status="needs_correction",
					verification_notes=(issue_payload.get("issue_reason") or "Document requires correction."),
					issue_reason=(issue_payload.get("issue_reason") or "Document requires correction."),
					required_action=(issue_payload.get("required_action") or "Please upload a corrected document."),
					issue_last_updated=now,
					verified_date=now,
				)
		elif application.audit_result == "red":
			rejection_reason = auditor_notes or "Rejected during audit review."
			application.documents.update(
				verification_status="rejected",
				verification_notes=rejection_reason,
				issue_reason=rejection_reason,
				required_action="Contact support for next steps.",
				issue_last_updated=now,
				verified_date=now,
			)

		if not (application.payment_confirmed or application.full_payment_status == "paid"):
			from core.email_branding import format_email_money, get_frontend_base_url

			customer_name = _application_customer_name(application)
			service_name = _application_service_label(application)
			dashboard_url = f"{get_frontend_base_url()}/dashboard"
			detail_rows = _application_email_detail_rows(application)

			if application.audit_result == "green":
				application = _apply_audit_snapshot(application)
				pay_url = _payment_upload_link(application)
				currency = _audit_currency()
				amount_due_label = format_email_money(
					to_major_units(application.amount_due_pence or 0, currency),
					currency=currency,
				)
				credit_label = format_email_money(
					to_major_units(application.audit_credit_pence or 0, currency),
					currency=currency,
				)
				detail_rows = _application_email_detail_rows(
					application,
					extra_rows=[
						("Assessment credit", credit_label),
					],
				)
				_send_application_email(
					application,
					subject=f"FlyOCI - Documents Approved · {service_name}",
					message=(
						f"Hi {customer_name},\n\n"
						f"Your documents for {service_name} have been verified.\n"
						f"Please complete your payment of {amount_due_label} to proceed.\n\n"
						f"{_application_details_plain(detail_rows)}\n\n"
						f"Pay now: {pay_url}\n\n"
						"FlyOCI"
					),
					html_message=_render_email_html(
						title="Your Documents Are Approved",
						body_html=(
							f"<p>Hi {escape(customer_name)},</p>"
							f"<p>Your documents for <strong>{escape(service_name)}</strong> have been verified.</p>"
							f"<p>Please complete your payment of <strong>{escape(amount_due_label)}</strong> to proceed.</p>"
							f"{_application_details_html(detail_rows)}"
						),
						cta_label="Pay Now",
						cta_url=pay_url,
					),
				)
			elif application.audit_result == "amber":
				findings_lines = []
				for finding in audit_report.findings.select_related("document").all().order_by("-created_at"):
					document_label = "Document"
					if finding.document:
						document_label = finding.document.document_name or finding.document.original_filename or finding.document.document_type
					findings_lines.append(
						f"- {document_label}: {finding.finding_description}"
						f" | Action: {finding.required_action or 'Please re-upload a corrected version.'}"
					)
				findings_text = "\n".join(findings_lines) if findings_lines else "- Please review and re-upload the required documents."
				_send_application_email(
					application,
					subject=f"FlyOCI - Documents Need Correction · {service_name}",
					message=(
						f"Hi {customer_name},\n\n"
						f"Please re-upload the following documents for your {service_name} application:\n"
						f"{findings_text}\n\n"
						f"{_application_details_plain(detail_rows)}\n\n"
						f"Dashboard: {dashboard_url}\n"
						"Deadline: please upload within 72 hours.\n\n"
						"FlyOCI"
					),
					html_message=_render_email_html(
						title="Documents Need Correction",
						body_html=(
							f"<p>Hi {escape(customer_name)},</p>"
							f"<p>Please re-upload the following documents for your <strong>{escape(service_name)}</strong> application:</p>"
							f"<pre style=\"white-space:pre-wrap;background:#f7fbff;padding:12px;border-radius:10px;border:1px solid #dce7f8;\">{escape(findings_text)}</pre>"
							f"{_application_details_html(detail_rows)}"
							"<p style=\"font-size:13px;color:#627d98;\">Deadline: please upload within 72 hours.</p>"
						),
						cta_label="Log In to Re-upload",
						cta_url=dashboard_url,
					),
				)
			elif application.audit_result == "red":
				reason = auditor_notes or "Please contact support for details."
				_send_application_email(
					application,
					subject=f"FlyOCI - Application Update · {service_name}",
					message=(
						f"Hi {customer_name},\n\n"
						f"Your {service_name} application cannot proceed.\n"
						f"Reason: {reason}\n\n"
						f"{_application_details_plain(detail_rows)}\n\n"
						"Please contact support@flyoci.com\n\n"
						"FlyOCI"
					),
					html_message=_render_email_html(
						title="Application Update",
						body_html=(
							f"<p>Hi {escape(customer_name)},</p>"
							f"<p>Your <strong>{escape(service_name)}</strong> application cannot proceed.</p>"
							f"<p>Reason: {escape(reason)}</p>"
							f"{_application_details_html(detail_rows)}"
							"<p>Please contact <a href=\"mailto:support@flyoci.com\">support@flyoci.com</a>.</p>"
						),
					),
				)

		payload = DocumentAuditSerializer(audit_report).data
		payload["checklist_items"] = _build_audit_checklist(application, audit_report)
		return api_success("Audit result saved successfully.", payload)


class FullPaymentCreateOrderAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	@transaction.atomic
	def post(self, request):
		core_user = get_or_create_core_user(request.user)
		serializer = FullPaymentCreateOrderSerializer(data=request.data)
		if not serializer.is_valid():
			return api_error(serializer.errors, error_code="VALIDATION_ERROR")

		validated_data = serializer.validated_data
		application = Application.objects.filter(customer_application_q(core_user), reference_number=validated_data["reference_number"]).select_related("service").first()
		if not application:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		requested_plan = str(validated_data.get("fee_plan_code") or "").strip()
		paid_locked = bool(application.payment_confirmed or application.full_payment_status == "paid")
		if requested_plan and not paid_locked:
			from core.evisa import plan_code_is_express, strip_express_overlay, with_express_overlay
			from core.fee_category_api import resolve_fee_plan

			requested_norm = requested_plan.lower()
			exact_plan = None
			if application.service_id:
				exact_plan = application.service.fee_plans.filter(plan_code=requested_plan, is_active=True).first()
				if exact_plan is None and (requested_norm == "express" or plan_code_is_express(requested_plan)):
					exact_plan = application.service.fee_plans.filter(plan_code__iexact="express", is_active=True).first()

			if exact_plan is not None:
				next_plan_code = exact_plan.plan_code
				plan_label = exact_plan.label
			elif requested_norm == "express" or plan_code_is_express(requested_plan):
				base = strip_express_overlay(requested_plan) or strip_express_overlay(application.fee_plan_code or "") or "standard"
				if base.lower() == "express":
					base = "standard"
				next_plan_code = with_express_overlay(base)
				plan_label = "Express"
			else:
				plan = resolve_fee_plan(application.service, requested_plan)
				if plan is None:
					return api_error(
						{"fee_plan_code": ["Selected fee plan is not available for this service."]},
						error_code="VALIDATION_ERROR",
					)
				next_plan_code = plan.plan_code
				plan_label = plan.label

			# Switching plan invalidates any pending Stripe session so amount stays correct.
			if (application.fee_plan_code or "").strip() != next_plan_code or application.full_payment_status == "created":
				application.fee_plan_code = next_plan_code
				application.fee_plan_fee_pence = None
				application.service_total_pence = 0
				application.full_payment_order_id = ""
				application.full_payment_status = ""
				if plan_code_is_express(next_plan_code):
					_append_audit_log(
						application,
						action="express_plan_selected",
						actor=f"customer:{core_user.email or core_user.id}",
						metadata={"fee_plan_code": next_plan_code, "fee_plan_label": plan_label},
					)
				application.save(
					update_fields=[
						"fee_plan_code",
						"fee_plan_fee_pence",
						"service_total_pence",
						"full_payment_order_id",
						"full_payment_status",
						"audit_logs",
						"updated_at",
					]
				)

		application = _apply_audit_snapshot(application)
		assessment_not_offered = int(application.audit_fee_pence or 0) <= 0
		audit_skipped_with_disclaimer = bool(application.audit_skipped and application.audit_skip_disclaimer_accepted)
		# When assessment is configured, full payment waits for an approved document check (or an explicit skip).
		if not assessment_not_offered and application.audit_result != "green" and not audit_skipped_with_disclaimer:
			return api_error(
				"Full service payment is available after your document check is approved, or if you skip the assessment and accept the risk acknowledgement.",
				error_code="AUDIT_NOT_APPROVED",
			)
		if (application.application_status or "").strip().lower() == "rejected" or (application.current_stage or "").strip().lower() == "closed":
			return api_error("Rejected applications cannot proceed to payment.", error_code="CASE_REJECTED")

		if not assessment_not_offered and not application.audit_fee_paid and not audit_skipped_with_disclaimer:
			return api_error(
				"Please pay the assessment fee first, or skip the assessment and accept the risk acknowledgement.",
				error_code="AUDIT_PAYMENT_REQUIRED",
			)
		if application.amount_due_pence <= 0:
			return api_error("No final payment is due for this application.", error_code="NO_AMOUNT_DUE")

		currency = _audit_currency()
		if application.full_payment_order_id and application.full_payment_status == "created":
			order_data = {
				"id": application.full_payment_order_id,
				"amount": application.amount_due_pence,
				"currency": currency,
				"receipt": f"full-{validated_data['reference_number']}",
			}
		else:
			success_url, cancel_url = build_stripe_return_urls(
				"/dashboard/document-audit",
				reference_number=validated_data["reference_number"],
				extra_query={"payment_kind": "full", "resume": "1"},
			)
			try:
				is_express = _application_is_express(application)
				order_data = create_stripe_checkout_session(
					amount_minor=application.amount_due_pence,
					currency=currency,
					product_name="FlyOCI Express Service Payment" if is_express else "FlyOCI Service Payment",
					metadata={
						"reference_number": validated_data["reference_number"],
						"purpose": "full_service_payment",
						"audit_credit_pence": str(application.audit_credit_pence),
						"fee_plan_code": application.fee_plan_code or "",
						"is_express": "1" if is_express else "0",
					},
					success_url=success_url,
					cancel_url=cancel_url,
					customer_email=core_user.email or "",
				)
			except ValueError as exc:
				return api_error(str(exc), error_code="PAYMENT_PROVIDER_ERROR", http_status=status.HTTP_502_BAD_GATEWAY)

			application.full_payment_order_id = order_data["id"]
			application.full_payment_status = "created"
			application.save(update_fields=["full_payment_order_id", "full_payment_status", "updated_at"])

		response_data = {
			"order": order_data,
			"checkout_url": order_data.get("url"),
			"publishable_key": settings.STRIPE_PUBLISHABLE_KEY,
			"key_id": settings.STRIPE_PUBLISHABLE_KEY,
			"currency": currency,
			"amount_pence": application.amount_due_pence,
			"amount_major": str(to_major_units(application.amount_due_pence, currency)),
			"audit_credit_pence": application.audit_credit_pence,
			"service_total_pence": application.service_total_pence,
			"reference_number": validated_data["reference_number"],
		}
		return api_success("Full payment order created successfully.", response_data, http_status=status.HTTP_201_CREATED)


class FullPaymentSelectPlanAPIView(APIView):
	"""Select standard/express fee plan before checkout; returns updated amounts."""

	permission_classes = [permissions.IsAuthenticated]

	@transaction.atomic
	def post(self, request):
		core_user = get_or_create_core_user(request.user)
		serializer = FullPaymentCreateOrderSerializer(data=request.data)
		if not serializer.is_valid():
			return api_error(serializer.errors, error_code="VALIDATION_ERROR")

		validated_data = serializer.validated_data
		application = (
			Application.objects.filter(customer_application_q(core_user), reference_number=validated_data["reference_number"])
			.select_related("service")
			.first()
		)
		if not application:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		if application.payment_confirmed or application.full_payment_status == "paid":
			return api_error("Payment plan cannot be changed after payment.", error_code="PAYMENT_LOCKED")

		requested_plan = str(validated_data.get("fee_plan_code") or "").strip()
		if not requested_plan:
			return api_error({"fee_plan_code": ["fee_plan_code is required."]}, error_code="VALIDATION_ERROR")

		from core.evisa import (
			parse_origin_option_id_from_plan_code,
			origin_option_plan_code,
			plan_code_is_express,
			strip_express_overlay,
			with_express_overlay,
			resolve_origin_visa_option,
		)
		from core.fee_category_api import resolve_fee_plan

		requested_norm = requested_plan.lower()
		exact_plan = None
		if application.service_id:
			exact_plan = application.service.fee_plans.filter(plan_code=requested_plan, is_active=True).first()
			if exact_plan is None and (requested_norm == "express" or plan_code_is_express(requested_plan)):
				exact_plan = application.service.fee_plans.filter(plan_code__iexact="express", is_active=True).first()

		plan_label = requested_plan
		if exact_plan is not None:
			application.fee_plan_code = exact_plan.plan_code
			application.fee_plan_fee_pence = None
			application.service_total_pence = 0
			plan_label = exact_plan.label
		elif requested_norm == "express" or plan_code_is_express(requested_plan):
			current = strip_express_overlay(requested_plan) or strip_express_overlay(application.fee_plan_code or "")
			if current.lower() == "express":
				current = "standard"
			option_id = parse_origin_option_id_from_plan_code(current)
			if option_id is None and getattr(application, "user", None):
				from core.evisa import _parse_origin_option_id

				option_id = _parse_origin_option_id(
					(application.user.evisa_registration_snapshot or {}).get("origin_option_id")
				)
			if option_id and resolve_origin_visa_option(option_id) is not None:
				application.fee_plan_code = with_express_overlay(origin_option_plan_code(option_id))
			elif current:
				application.fee_plan_code = with_express_overlay(current)
			else:
				application.fee_plan_code = "express"
			plan_label = "Express Service"
		elif requested_norm in {"standard", "default"} or requested_plan:
			current = application.fee_plan_code or ""
			if plan_code_is_express(current) and not exact_plan:
				base = strip_express_overlay(current)
				if base.lower() == "express":
					plan = resolve_fee_plan(application.service, "standard")
					application.fee_plan_code = (plan.plan_code if plan else "standard")
					application.fee_plan_fee_pence = None
					application.service_total_pence = 0
					plan_label = plan.label if plan else "Standard"
				else:
					application.fee_plan_code = base or "standard"
					plan_label = "Standard"
			else:
				plan = resolve_fee_plan(application.service, requested_plan)
				if plan is None:
					return api_error(
						{"fee_plan_code": ["Selected fee plan is not available for this service."]},
						error_code="VALIDATION_ERROR",
					)
				application.fee_plan_code = plan.plan_code
				application.fee_plan_fee_pence = None
				application.service_total_pence = 0
				plan_label = plan.label
		else:
			return api_error(
				{"fee_plan_code": ["Selected fee plan is not available for this service."]},
				error_code="VALIDATION_ERROR",
			)

		# Invalidate pending checkout if amount will change
		if application.full_payment_status == "created":
			application.full_payment_order_id = ""
			application.full_payment_status = ""
		if plan_code_is_express(application.fee_plan_code):
			_append_audit_log(
				application,
				action="express_plan_selected",
				actor=f"customer:{core_user.email or core_user.id}",
				metadata={"fee_plan_code": application.fee_plan_code, "fee_plan_label": plan_label},
			)
		application.save(
			update_fields=[
				"fee_plan_code",
				"fee_plan_fee_pence",
				"service_total_pence",
				"full_payment_order_id",
				"full_payment_status",
				"audit_logs",
				"updated_at",
			]
		)
		application = _apply_audit_snapshot(application)

		return api_success(
			"Fee plan updated successfully.",
			{
				"reference_number": application.reference_number,
				"fee_plan_code": application.fee_plan_code,
				"fee_plan_label": plan_label,
				"is_express": _application_is_express(application),
				"service_total_pence": application.service_total_pence,
				"audit_credit_pence": application.audit_credit_pence,
				"amount_due_pence": application.amount_due_pence,
			},
		)


PRIORITY_RANK = Case(
	When(priority='urgent', then=4),
	When(priority='high', then=3),
	When(priority='medium', then=2),
	When(priority='low', then=1),
	default=0,
	output_field=IntegerField(),
)


# ============================================
# TASK MANAGEMENT API VIEWS
# ============================================

class TaskListAPIView(APIView):
	"""List tasks with optional filters by staff member or status"""
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated, StaffRolePermission]
	allowed_staff_roles = ['admin', 'ops_manager', 'case_processor', 'reviewer', 'support_agent']

	def get(self, request):
		assigned_staff_id = request.query_params.get('assigned_staff_id')
		status_filter = request.query_params.get('status')
		application_id_raw = request.query_params.get('application_id')
		limit = int(request.query_params.get('limit', 50))

		try:
			from core.services.task_completion_service import (
				backfill_form_filling_after_payment,
				backfill_payment_pending_wait_tasks,
				credit_auto_closed_reviews_to_assessment_staff,
			)

			backfill_payment_pending_wait_tasks()
			backfill_form_filling_after_payment()
			credit_auto_closed_reviews_to_assessment_staff()
		except Exception:
			logger.exception("backfill_payment_pending_wait_tasks failed on task list")

		tasks = (
			Task.objects
			.select_related('application', 'application__user', 'application__service', 'assigned_staff')
			.annotate(
				priority_rank=PRIORITY_RANK,
				express_rank=Case(
					When(
						Q(application__fee_plan_code__iexact="express")
						| Q(application__fee_plan_code__istartswith="express")
						| Q(application__fee_plan_code__iendswith="__express")
						| Q(application__fee_plan_code__iexact="urgent")
						| Q(application__fee_plan_code__istartswith="urgent"),
						then=1,
					),
					default=0,
					output_field=IntegerField(),
				),
			)
			.order_by('-express_rank', '-priority_rank', 'deadline')
		)

		# Non managers may only list their own assigned tasks.
		# Line staff: also hide leftover tasks on cases currently owned by someone else
		# (same primary-assignee rule as Overview "Assigned staff").
		actor = request.user if isinstance(request.user, StaffUser) else None
		if actor and normalize_staff_role(actor) in STAFF_CASE_MANAGER_ROLES:
			try:
				from core.services.task_assignment_service import (
					auto_assign_unassigned_tasks,
					count_unassigned_pending_tasks,
				)

				if count_unassigned_pending_tasks() > 0:
					auto_assign_unassigned_tasks()
			except Exception:
				logger.exception("Silent auto-assign on task list failed")
		if actor and normalize_staff_role(actor) not in STAFF_CASE_MANAGER_ROLES:
			if staff_requires_case_isolation(actor):
				tasks = filter_tasks_for_staff_case_owner(tasks, actor)
			else:
				tasks = tasks.filter(assigned_staff_id=actor.id)
		elif assigned_staff_id:
			tasks = tasks.filter(assigned_staff_id=assigned_staff_id)
		if application_id_raw:
			try:
				tasks = tasks.filter(application_id=int(application_id_raw))
			except (TypeError, ValueError):
				pass
		if status_filter:
			tasks = tasks.filter(status=status_filter)

		from core.services.task_completion_service import exclude_replaced_duplicate_tasks

		if not application_id_raw:
			tasks = exclude_replaced_duplicate_tasks(tasks)
		tasks = tasks[:limit]
		task_list = list(tasks)
		try:
			from core.services.task_completion_service import sync_obsolete_open_tasks

			sync_obsolete_open_tasks(tasks=task_list)
		except Exception:
			logger.exception("sync_obsolete_open_tasks failed on task list")
		view_mode = (request.query_params.get("view") or "").strip().lower()
		# Line-staff My Cases / dashboard still send the old task list. Collapse there
		# so one application cannot appear as many completed task rows.
		is_line_staff = bool(
			actor and normalize_staff_role(actor) not in STAFF_CASE_MANAGER_ROLES
		)
		if view_mode != "full" and (view_mode == "my_cases" or assigned_staff_id or is_line_staff):
			from core.services.task_completion_service import collapse_tasks_one_per_case

			staff_id = getattr(actor, "id", None) if actor else None
			if assigned_staff_id:
				try:
					staff_id = int(assigned_staff_id)
				except (TypeError, ValueError):
					pass
			task_list = collapse_tasks_one_per_case(task_list, staff_id)
		serializer = TaskListSerializer(task_list, many=True)
		return api_success("Tasks retrieved successfully.", serializer.data)


_ALL_CASES_OPEN_TASK_STATUSES = frozenset({"new", "in_progress", "blocked"})
_ALL_CASES_KANBAN_LABELS = {
	"NEW_LEAD": "New lead",
	"ASSESSMENT_PENDING": "Assessment pending",
	"ASSESSMENT_COMPLETED": "Assessment completed",
	"DOCUMENTS_REQUIRED": "Documents required",
	"PAYMENT_PENDING": "Payment pending",
	"DOCUMENT_UPLOAD_PENDING": "Document upload pending",
	"FORM_FILLING": "Form filling",
	"REVIEW_PENDING": "Form review",
	"READY_FOR_SUBMISSION": "Submission",
	"SUBMITTED": "Submitted",
	"DELIVERED": "Delivered",
}


def _is_superseded_all_cases_task(task: Task) -> bool:
	notes = (getattr(task, "completion_notes", "") or "").lower()
	return (
		"superseded" in notes
		or "replaced by a newer" in notes
		or "replaced by a consolidated" in notes
	)


def _is_system_closed_all_cases_task(task: Task) -> bool:
	status = (getattr(task, "status", "") or "").strip().lower()
	notes = (getattr(task, "completion_notes", "") or "").lower()
	if status == "cancelled":
		return True
	if "auto-completed" in notes:
		return True
	return False


def _staff_payload_for_all_cases(staff: StaffUser | None) -> dict:
	if not staff:
		return {
			"assigned_staff": None,
			"assigned_staff_name": None,
			"assigned_staff_role": None,
		}
	name = (getattr(staff, "full_name", None) or getattr(staff, "username", None) or "").strip() or None
	return {
		"assigned_staff": staff.id,
		"assigned_staff_name": name,
		"assigned_staff_role": getattr(staff, "role", None),
	}


def _assignee_for_all_cases(application: Application) -> StaffUser | None:
	"""Prefer a live open-task owner, else the most recent staff who owned any task on the case."""
	tasks = [
		task
		for task in application.tasks.all()
		if getattr(task, "assigned_staff_id", None) and not _is_superseded_all_cases_task(task)
	]
	open_assigned = [
		task
		for task in tasks
		if (task.status or "").strip().lower() in _ALL_CASES_OPEN_TASK_STATUSES
	]
	chosen = (open_assigned or tasks)
	if not chosen:
		return None
	staff = getattr(chosen[0], "assigned_staff", None)
	if staff and getattr(staff, "is_active", True):
		return staff
	return None


def _primary_task_for_all_cases(application: Application) -> Task | None:
	tasks = [
		task
		for task in application.tasks.all()
		if not _is_superseded_all_cases_task(task) and not _is_system_closed_all_cases_task(task)
	]
	open_tasks = [task for task in tasks if (task.status or "").strip().lower() in _ALL_CASES_OPEN_TASK_STATUSES]
	if open_tasks:
		return open_tasks[0]
	return tasks[0] if tasks else None


def _all_cases_row_without_task(application: Application) -> dict:
	stage = ApplicationListCreateAPIView.resolve_kanban_stage_for_app(application)
	label = _ALL_CASES_KANBAN_LABELS.get(stage, str(stage or "New lead").replace("_", " ").title())
	app_status = (application.application_status or "").strip().lower()
	if stage in {"DELIVERED", "CLOSED"} or app_status in {"completed", "dispatched", "closed"}:
		status_value = "completed"
	elif stage == "SUBMITTED" or app_status == "submitted":
		status_value = "in_progress"
	elif stage in {"PAYMENT_PENDING", "DOCUMENT_UPLOAD_PENDING", "DOCUMENTS_REQUIRED"} or app_status in {
		"payment_pending",
		"correction_requested",
	}:
		status_value = "blocked"
	elif stage in {
		"ASSESSMENT_PENDING",
		"ASSESSMENT_COMPLETED",
		"FORM_FILLING",
		"REVIEW_PENDING",
		"READY_FOR_SUBMISSION",
	}:
		status_value = "in_progress"
	else:
		status_value = "new"
	service = getattr(application, "service", None)
	row = {
		"id": 0,
		"application": application.id,
		"application_reference": application.reference_number or "",
		"service_name": (getattr(service, "service_name", None) or getattr(application, "service_type", "") or ""),
		"customer_name": _applicant_name(application),
		"task_type": str(stage or "new_lead").lower(),
		"task_label": label,
		"description": "",
		"status": status_value,
		"effective_status": status_value,
		"application_stage": application.current_stage,
		"application_status": application.application_status,
		"application_kanban_stage": stage,
		"fee_plan_code": application.fee_plan_code,
		"is_express": _application_is_express(application),
		"priority": "medium",
		"deadline": None,
		"completion_notes": None,
		"created_at": application.created_at.isoformat() if application.created_at else None,
		"updated_at": application.updated_at.isoformat() if application.updated_at else None,
		"completed_at": None,
		"completed_by": None,
		"completed_by_name": None,
	}
	row.update(_staff_payload_for_all_cases(_assignee_for_all_cases(application)))
	return row


class StaffAllCasesListAPIView(APIView):
	"""Read-only directory of every application, including cases with no staff assignee."""
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated, StaffRolePermission]
	allowed_staff_roles = ['admin', 'ops_manager', 'case_processor', 'reviewer', 'support_agent']

	def get(self, request):
		limit = min(int(request.query_params.get('limit', 500)), 1000)
		status_filter = (request.query_params.get('status') or "").strip().lower()

		try:
			from core.services.task_completion_service import (
				backfill_form_filling_after_payment,
				backfill_payment_pending_wait_tasks,
				credit_auto_closed_reviews_to_assessment_staff,
			)

			backfill_payment_pending_wait_tasks()
			backfill_form_filling_after_payment()
			credit_auto_closed_reviews_to_assessment_staff()
		except Exception:
			logger.exception("backfill_payment_pending_wait_tasks failed on all cases list")

		express_rank = Case(
			When(
				Q(fee_plan_code__iexact="express")
				| Q(fee_plan_code__istartswith="express")
				| Q(fee_plan_code__iendswith="__express")
				| Q(fee_plan_code__iexact="urgent")
				| Q(fee_plan_code__istartswith="urgent"),
				then=1,
			),
			default=0,
			output_field=IntegerField(),
		)
		task_prefetch = Prefetch(
			"tasks",
			queryset=Task.objects.select_related(
				"assigned_staff",
				"completed_by",
				"application",
				"application__user",
				"application__service",
			).order_by("-updated_at", "-id"),
		)
		applications = list(
			Application.objects.select_related("user", "service")
			.prefetch_related(task_prefetch)
			.annotate(express_rank=express_rank)
			.order_by("-express_rank", "-updated_at", "-id")[:limit]
		)

		picked_tasks: list[Task] = []
		pending_rows: list[tuple[Application, Task | None]] = []
		for application in applications:
			task = _primary_task_for_all_cases(application)
			if status_filter:
				task_status = (getattr(task, "status", "") or "").strip().lower() if task else "new"
				if task_status != status_filter:
					continue
			pending_rows.append((application, task))
			if task:
				picked_tasks.append(task)

		try:
			from core.services.task_completion_service import sync_obsolete_open_tasks

			sync_obsolete_open_tasks(tasks=picked_tasks)
		except Exception:
			logger.exception("sync_obsolete_open_tasks failed on all cases list")

		rows: list[dict] = []
		for application, task in pending_rows:
			if task:
				row = TaskListSerializer(task).data
				if not row.get("assigned_staff"):
					row.update(_staff_payload_for_all_cases(_assignee_for_all_cases(application)))
				rows.append(row)
			else:
				rows.append(_all_cases_row_without_task(application))
		return api_success("All cases retrieved successfully.", rows)


class TaskDetailAPIView(APIView):
	"""Get, update, or delete a specific task"""
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated, StaffRolePermission]
	allowed_staff_roles = ['admin', 'ops_manager', 'case_processor', 'reviewer']

	def get(self, request, task_id):
		task = Task.objects.filter(id=task_id).select_related('application', 'application__user', 'assigned_staff').first()
		if not task:
			return api_error("Task not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		denied = _deny_if_staff_lacks_task_access(request.user, task)
		if denied:
			return denied

		serializer = TaskSerializer(task)
		return api_success("Task retrieved successfully.", serializer.data)

	def patch(self, request, task_id):
		task = Task.objects.filter(id=task_id).select_related("application", "application__user", "assigned_staff").first()
		if not task:
			return api_error("Task not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		denied = _deny_if_staff_lacks_task_access(request.user, task)
		if denied:
			return denied

		previous_status = task.status
		actor = request.user if isinstance(request.user, StaffUser) else None

		# Only allow updating specific fields
		allowed_fields = ['status', 'priority', 'completion_notes', 'completed_at', 'is_sla_breached']
		for field in allowed_fields:
			if field in request.data:
				setattr(task, field, request.data[field])

		if "status" in request.data and str(request.data["status"]).strip().lower() == "completed" and not task.completed_at:
			task.completed_at = timezone.now()

		# Populate unused turnaround field when completing.
		if str(getattr(task, "status", "") or "").strip().lower() == "completed":
			end_ts = task.completed_at or timezone.now()
			if task.created_at and end_ts >= task.created_at:
				task.time_taken_minutes = int((end_ts - task.created_at).total_seconds() // 60)
			if actor and not task.completed_by_id:
				task.completed_by = actor
		elif "status" in request.data and str(request.data["status"]).strip().lower() in {
			"new",
			"in_progress",
			"blocked",
		}:
			task.completed_by = None

		task.updated_at = timezone.now()
		task.save()

		if "status" in request.data:
			new_status = str(request.data["status"]).strip().lower()
			prev_status = str(previous_status or "").strip().lower()
			need_help = str(request.data.get("need_help") or "").strip().lower() in {"1", "true", "yes"}
			help_message = str(request.data.get("help_message") or "").strip()

			# Need-help must notify even if the task is already Waiting (re-send / already blocked).
			if need_help and new_status == "blocked":
				from core.services.task_notification_service import notify_staff_help_needed

				if help_message:
					task.completion_notes = help_message
					task.save(update_fields=["completion_notes", "updated_at"])
				notify_staff_help_needed(
					task,
					actor=actor,
					help_message=help_message or task.completion_notes or "",
				)
			elif "status" in request.data:
				notify_admins_task_status_change(
					task,
					previous_status=previous_status,
					new_status=str(request.data["status"]),
					actor=actor,
				)

			if new_status in {"completed", "cancelled"}:
				try:
					from core.services.admin_pending_action_reminder_service import resolve_task_action_alerts

					resolve_task_action_alerts(task)
				except Exception:
					pass
			# After document review completes on a paid case, create form-filling work
			# so Pipeline FORM FILLING has a matching Workload task.
			if (
				new_status == "completed"
				and prev_status != "completed"
				and str(getattr(task, "task_type", "") or "").strip().lower() == "document_review"
				and task.application_id
			):
				try:
					app = task.application
					current_stage = (getattr(app, "current_stage", "") or "").strip().lower()
					app_status = (getattr(app, "application_status", "") or "").strip().lower()
					persisted = ApplicationListCreateAPIView.normalize_persisted_kanban_stage(
						getattr(app, "kanban_stage", "") or ""
					)
					already_advanced = (
						persisted in {"READY_FOR_SUBMISSION", "SUBMITTED", "DELIVERED"}
						or current_stage in {"submitted", "decision_received", "closed"}
						or app_status in {"completed", "submitted", "dispatched"}
					)
					if not already_advanced:
						_ensure_payment_confirmed_processing_task(app)
					if ApplicationListCreateAPIView._application_is_fully_paid(app):
						still_has_open_review = ApplicationListCreateAPIView._has_open_tasks(
							app, ("document_review", "audit")
						)
						# Never drag a submitted/delivered case back to Form Filling.
						if not still_has_open_review and not already_advanced:
							app.kanban_stage = "FORM_FILLING"
							app.save(update_fields=["kanban_stage", "updated_at"])
				except Exception:
					pass

		serializer = TaskSerializer(task)
		return api_success("Task updated successfully.", serializer.data)


class TaskAssignStaffAPIView(APIView):
	"""Manually assign or reassign a task to a staff member"""
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated, StaffRolePermission]
	allowed_staff_roles = ['admin', 'ops_manager']
	required_modules = ["workload", "kanban"]

	def post(self, request):
		task_id = request.data.get('task_id')
		staff_id = request.data.get('staff_id')

		if not task_id or not staff_id:
			return api_error("task_id and staff_id are required.", error_code="VALIDATION_ERROR")

		task = Task.objects.filter(id=task_id).select_related("application", "application__user").first()
		if not task:
			return api_error("Task not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		staff = StaffUser.objects.filter(id=staff_id, is_active=True).first()
		if not staff:
			return api_error("Staff member not found or is inactive.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		from core.services.task_assignment_service import staff_can_own_cases

		if not staff_can_own_cases(staff):
			return api_error(
				"Cases must be assigned to staff, not System Admin.",
				error_code="INVALID_ASSIGNEE",
				http_status=status.HTTP_400_BAD_REQUEST,
			)

		assigned_by = request.user if isinstance(request.user, StaffUser) else None

		task.assigned_staff = staff
		task.updated_at = timezone.now()
		task.save(update_fields=["assigned_staff", "updated_at"])

		notify_staff_task_assigned(task, assigned_by=assigned_by, assignment_source="manual")

		serializer = TaskSerializer(task)
		return api_success("Task assigned successfully.", serializer.data)


class StaffTaskPeerReassignAPIView(APIView):
	"""Allow a staff member to reassign a task currently assigned to themselves."""

	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated, StaffRolePermission]
	allowed_staff_roles = ["admin", "ops_manager", "case_processor", "reviewer", "support_agent"]
	required_modules = ["kanban"]

	def post(self, request, task_id: int):
		actor = request.user if isinstance(request.user, StaffUser) else None
		if not actor:
			return api_error("Staff authentication required.", error_code="UNAUTHORIZED", http_status=status.HTTP_401_UNAUTHORIZED)

		staff_id = request.data.get("staff_id")
		if not staff_id:
			return api_error("staff_id is required.", error_code="VALIDATION_ERROR")

		task = Task.objects.filter(id=task_id).select_related("application", "application__user", "assigned_staff").first()
		if not task:
			return api_error("Task not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		if not task.assigned_staff_id or int(task.assigned_staff_id) != int(actor.id):
			return api_error(
				"You can only reassign tasks currently assigned to you.",
				error_code="FORBIDDEN",
				http_status=status.HTTP_403_FORBIDDEN,
			)

		try:
			target_id = int(staff_id)
		except (TypeError, ValueError):
			return api_error("staff_id must be an integer.", error_code="VALIDATION_ERROR")

		if target_id == int(actor.id):
			return api_error("Choose a different staff member.", error_code="VALIDATION_ERROR")

		target = StaffUser.objects.filter(id=target_id, is_active=True).first()
		if not target:
			return api_error("Staff member not found or is inactive.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		from core.services.task_assignment_service import staff_can_own_cases

		if not staff_can_own_cases(target):
			return api_error(
				"Cases must be assigned to staff, not System Admin.",
				error_code="INVALID_ASSIGNEE",
				http_status=status.HTTP_400_BAD_REQUEST,
			)

		# Prefer available (non full-day/sick) staff; still allow half-day.
		available_ids = set(task_assignment_service.get_available_staff().values_list("id", flat=True))
		if target.id not in available_ids:
			return api_error(
				"That staff member is unavailable (on leave) today.",
				error_code="STAFF_UNAVAILABLE",
				http_status=status.HTTP_400_BAD_REQUEST,
			)

		# Peer reassign is only for staff who are on leave today.
		from core.services.workload_reassign_approval import (
			_reassign_request_payload,
			create_pending_reassign_request,
			get_workload_settings,
			staff_on_leave_today,
		)

		actor_is_admin = (getattr(actor, "role", "") or "").strip().lower() == "admin"
		leave_today = staff_on_leave_today(actor)
		if not actor_is_admin and leave_today is None:
			return api_error(
				"Reassign is only available when you are marked on leave today.",
				error_code="NOT_ON_LEAVE",
				http_status=status.HTTP_400_BAD_REQUEST,
			)

		# When admin enables the toggle, on-leave peer reassigns need approval.
		settings_row = get_workload_settings()
		if settings_row.require_admin_approval_on_leave_reassign and not actor_is_admin and leave_today is not None:
			note = str(request.data.get("note") or "").strip()
			req = create_pending_reassign_request(task=task, actor=actor, target=target, note=note)
			req = TaskReassignRequest.objects.select_related(
				"task",
				"task__application",
				"from_staff",
				"to_staff",
				"requested_by",
			).get(pk=req.pk)
			return api_success(
				"Reassign request submitted. Waiting for admin approval.",
				{
					"pending_approval": True,
					"request": _reassign_request_payload(req),
				},
				http_status=status.HTTP_202_ACCEPTED,
			)

		task.assigned_staff = target
		task.updated_at = timezone.now()
		task.save(update_fields=["assigned_staff", "updated_at"])

		notify_staff_task_assigned(task, assigned_by=actor, assignment_source="peer_reassign", staff=target)

		serializer = TaskSerializer(task)
		return api_success("Task reassigned successfully.", serializer.data)


class TaskAutoAssignAPIView(APIView):
	"""Auto-assign all unassigned tasks evenly across available staff"""
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated, StaffRolePermission]
	allowed_staff_roles = ['admin', 'ops_manager']
	required_modules = ["workload", "kanban"]

	def post(self, request):
		result = task_assignment_service.auto_assign_unassigned_tasks()
		assigned_count = int(result.get('assigned_count') or 0)

		if assigned_count == 0:
			reason = result.get('reason') or 'NO_UNASSIGNED_TASKS'
			if reason == 'NO_ELIGIBLE_STAFF':
				message = 'No active case processor, reviewer, or ops manager available to assign tasks.'
			else:
				message = (
					'No unassigned pending tasks in the queue. '
					'Every pending task already has an active staff member.'
				)
		else:
			message = f"Auto-assigned {assigned_count} task(s)."

		return api_success(
			message,
			{
				'assigned_count': assigned_count,
				'staff_assignments': result.get('staff_assignments') or {},
				'unassigned_pending_count': result.get('unassigned_pending_count', 0),
				'eligible_staff_count': result.get('eligible_staff_count', 0),
				'reason': result.get('reason'),
			},
			http_status=status.HTTP_200_OK,
		)




class AdminTaskAssignDirectAPIView(APIView):
	"""Admin endpoint to assign any task directly to ops manager or any staff"""
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated, StaffRolePermission]
	allowed_staff_roles = ['admin']
	required_modules = ["workload", "kanban"]

	def post(self, request):
		task_id = request.data.get('task_id')
		staff_id = request.data.get('staff_id')

		if not task_id or not staff_id:
			return api_error("task_id and staff_id are required.", error_code="VALIDATION_ERROR")

		task = Task.objects.filter(id=task_id).select_related("application", "application__user").first()
		if not task:
			return api_error("Task not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		staff = StaffUser.objects.filter(id=staff_id).first()
		if not staff:
			return api_error("Staff member not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		from core.services.task_assignment_service import staff_can_own_cases

		if not staff_can_own_cases(staff):
			return api_error(
				"Cases must be assigned to staff, not System Admin.",
				error_code="INVALID_ASSIGNEE",
				http_status=status.HTTP_400_BAD_REQUEST,
			)

		task.assigned_staff = staff
		task.updated_at = timezone.now()
		task.save(update_fields=["assigned_staff", "updated_at"])

		assigned_by = request.user if isinstance(request.user, StaffUser) else None
		notify_staff_task_assigned(task, assigned_by=assigned_by, assignment_source="admin")

		serializer = TaskSerializer(task)
		return api_success("Task assigned by admin successfully.", serializer.data)




class FullPaymentVerifyAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	@transaction.atomic
	def post(self, request):
		core_user = get_or_create_core_user(request.user)
		serializer = FullPaymentSerializer(data=request.data)
		if not serializer.is_valid():
			return api_error(serializer.errors, error_code="VALIDATION_ERROR")

		validated_data = serializer.validated_data
		application = Application.objects.filter(customer_application_q(core_user), reference_number=validated_data["reference_number"]).select_related("service").first()
		if not application:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		stripe_session_id = validated_data["stripe_session_id"]
		try:
			payment_data = verify_stripe_checkout_session(
				stripe_session_id,
				expected_reference=validated_data["reference_number"],
				expected_purpose="full_service_payment",
			)
		except ValueError as exc:
			return api_error(str(exc), error_code="INVALID_SIGNATURE", http_status=status.HTTP_400_BAD_REQUEST)

		if application.payment_confirmed and application.full_payment_id == payment_data["payment_id"]:
			return api_success("Full payment already verified.", ApplicationSerializer(application).data)

		if application.full_payment_order_id and application.full_payment_order_id != stripe_session_id:
			return api_error("Payment order does not match this application.", error_code="PAYMENT_MISMATCH", http_status=status.HTTP_400_BAD_REQUEST)

		application = _apply_audit_snapshot(application)
		assessment_not_offered = int(application.audit_fee_pence or 0) <= 0
		audit_skipped_with_disclaimer = bool(application.audit_skipped and application.audit_skip_disclaimer_accepted)
		if not assessment_not_offered and application.audit_result != "green" and not audit_skipped_with_disclaimer:
			return api_error(
				"Full service payment can only be confirmed after your document check is approved, or if you skipped the assessment with the risk acknowledgement.",
				error_code="AUDIT_NOT_APPROVED",
				http_status=status.HTTP_400_BAD_REQUEST,
			)
		if (application.application_status or "").strip().lower() == "rejected" or (application.current_stage or "").strip().lower() == "closed":
			return api_error("Rejected applications cannot proceed to payment.", error_code="CASE_REJECTED", http_status=status.HTTP_400_BAD_REQUEST)
		has_documents = (
			Document.objects.filter(application=application)
			.exclude(file_path__isnull=True)
			.exclude(file_path="")
			.exists()
		)
		application.full_payment_id = payment_data["payment_id"]
		application.full_payment_order_id = stripe_session_id
		application.full_payment_status = "paid"
		application.payment_confirmed = True
		application.payment_confirmed_at = timezone.now()
		application.current_stage = "in_preparation" if has_documents else "paid"
		application.application_status = "paid"
		application.kanban_stage = None
		application.amount_due_pence = 0
		_append_audit_log(
			application,
			action="full_payment_verified",
			actor=f"customer:{core_user.email or core_user.id}",
		)
		application.save(
			update_fields=[
				"full_payment_id",
				"full_payment_status",
				"payment_confirmed",
				"payment_confirmed_at",
				"current_stage",
				"application_status",
				"kanban_stage",
				"amount_due_pence",
				"audit_logs",
				"updated_at",
			]
		)
		_ensure_payment_confirmed_processing_task(application)
		_queue_payment_confirmed_upload_email(application)

		return api_success("Full payment verified successfully.", ApplicationSerializer(application).data)


def _application_ready_for_full_payment(application: Application) -> tuple[bool, str]:
	application = _apply_audit_snapshot(application)
	assessment_not_offered = int(application.audit_fee_pence or 0) <= 0
	audit_skipped_with_disclaimer = bool(application.audit_skipped and application.audit_skip_disclaimer_accepted)
	if (application.application_status or "").strip().lower() == "rejected" or (application.current_stage or "").strip().lower() == "closed":
		return False, "Rejected applications cannot proceed to payment."
	if not assessment_not_offered and application.audit_result != "green" and not audit_skipped_with_disclaimer:
		return False, "Full service payment is available after document check approval, or if assessment is skipped with risk acknowledgement."
	if not assessment_not_offered and not application.audit_fee_paid and not audit_skipped_with_disclaimer:
		return False, "Please pay the assessment fee first, or skip the assessment and accept the risk acknowledgement."
	if int(application.amount_due_pence or 0) <= 0 and not (application.payment_confirmed or application.full_payment_status == "paid"):
		return False, "No final payment is due for one or more applications."
	return True, ""


def _mark_application_full_payment_paid(application: Application, *, payment_id: str, stripe_session_id: str, actor: str) -> Application:
	has_documents = (
		Document.objects.filter(application=application)
		.exclude(file_path__isnull=True)
		.exclude(file_path="")
		.exists()
	)
	application.full_payment_id = payment_id
	application.full_payment_order_id = stripe_session_id
	application.full_payment_status = "paid"
	application.payment_confirmed = True
	application.payment_confirmed_at = timezone.now()
	# Payment first: stay on paid until documents arrive, then move to preparation.
	application.current_stage = "in_preparation" if has_documents else "paid"
	application.application_status = "paid"
	application.kanban_stage = None
	application.amount_due_pence = 0
	_append_audit_log(application, action="full_payment_verified", actor=actor)
	application.save(
		update_fields=[
			"full_payment_id",
			"full_payment_order_id",
			"full_payment_status",
			"payment_confirmed",
			"payment_confirmed_at",
			"current_stage",
			"application_status",
			"kanban_stage",
			"amount_due_pence",
			"audit_logs",
			"updated_at",
		]
	)
	_ensure_payment_confirmed_processing_task(application)
	_queue_payment_confirmed_upload_email(application)
	return application


class CartFullPaymentCreateOrderAPIView(APIView):
	"""One Stripe Checkout for multiple applications in a multi-applicant order."""

	permission_classes = [permissions.IsAuthenticated]

	@transaction.atomic
	def post(self, request):
		core_user = get_or_create_core_user(request.user)
		serializer = CartFullPaymentCreateOrderSerializer(data=request.data)
		if not serializer.is_valid():
			return api_error(serializer.errors, error_code="VALIDATION_ERROR")

		raw_refs = [str(item or "").strip().upper() for item in serializer.validated_data["reference_numbers"]]
		# Preserve order, drop empties/duplicates.
		reference_numbers: list[str] = []
		seen: set[str] = set()
		for ref in raw_refs:
			if not ref or ref in seen:
				continue
			seen.add(ref)
			reference_numbers.append(ref)

		if len(reference_numbers) < 1:
			return api_error("At least one application reference is required.", error_code="VALIDATION_ERROR")

		applications = list(
			Application.objects.filter(customer_application_q(core_user), reference_number__in=reference_numbers).select_related("service")
		)
		by_ref = {(app.reference_number or "").strip().upper(): app for app in applications}
		missing = [ref for ref in reference_numbers if ref not in by_ref]
		if missing:
			return api_error(
				f"Application(s) not found: {', '.join(missing)}",
				error_code="NOT_FOUND",
				http_status=status.HTTP_404_NOT_FOUND,
			)

		ordered_apps = [by_ref[ref] for ref in reference_numbers]
		line_items: list[dict] = []
		total_pence = 0
		for app in ordered_apps:
			app = _apply_audit_snapshot(app)
			ok, reason = _application_ready_for_full_payment(app)
			if not ok:
				return api_error(
					f"{app.reference_number}: {reason}",
					error_code="CART_PAYMENT_BLOCKED",
					http_status=status.HTTP_400_BAD_REQUEST,
				)
			if app.payment_confirmed or app.full_payment_status == "paid":
				continue
			amount = int(app.amount_due_pence or 0)
			if amount <= 0:
				continue
			service_label = (
				getattr(getattr(app, "service", None), "service_name", None)
				or getattr(app, "service_type", None)
				or "Service"
			)
			plan_tag = " · Express" if _application_is_express(app) else ""
			line_items.append(
				{
					"reference_number": app.reference_number,
					"label": f"{service_label}{plan_tag} ({app.reference_number})",
					"amount_pence": amount,
				}
			)
			total_pence += amount
			app.full_payment_status = "created"
			app.save(update_fields=["full_payment_status", "updated_at"])

		if total_pence <= 0:
			return api_error("No final payment is due for these applications.", error_code="NO_AMOUNT_DUE")

		currency = _audit_currency()
		primary_ref = reference_numbers[0]
		success_url, cancel_url = build_stripe_return_urls(
			"/dashboard/document-audit",
			reference_number=primary_ref,
			extra_query={"payment_kind": "cart_full", "resume": "1"},
		)
		refs_csv = ",".join(reference_numbers)
		any_express = any(_application_is_express(app) for app in ordered_apps)
		try:
			order_data = create_stripe_checkout_session(
				amount_minor=total_pence,
				currency=currency,
				product_name=(
					f"FlyOCI Express Order ({len(line_items)} application{'s' if len(line_items) != 1 else ''})"
					if any_express
					else f"FlyOCI Order ({len(line_items)} application{'s' if len(line_items) != 1 else ''})"
				),
				metadata={
					"reference_number": primary_ref,
					"reference_numbers": refs_csv,
					"purpose": "cart_full_service_payment",
					"is_express": "1" if any_express else "0",
				},
				success_url=success_url,
				cancel_url=cancel_url,
				customer_email=core_user.email or "",
			)
		except ValueError as exc:
			return api_error(str(exc), error_code="PAYMENT_ERROR", http_status=status.HTTP_400_BAD_REQUEST)

		session_id = str(order_data.get("id") or "")
		for app in ordered_apps:
			if app.payment_confirmed or app.full_payment_status == "paid":
				continue
			app.full_payment_order_id = session_id
			app.full_payment_status = "created"
			app.save(update_fields=["full_payment_order_id", "full_payment_status", "updated_at"])

		return api_success(
			"Cart checkout session created.",
			{
				"order_id": session_id,
				"stripe_session_id": session_id,
				"checkout_url": order_data.get("url"),
				"amount_pence": total_pence,
				"amount_major": str(to_major_units(total_pence, currency)),
				"currency": currency,
				"reference_numbers": reference_numbers,
				"line_items": line_items,
				"key_id": getattr(settings, "STRIPE_PUBLISHABLE_KEY", "") or "",
			},
		)


class CartFullPaymentVerifyAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	@transaction.atomic
	def post(self, request):
		core_user = get_or_create_core_user(request.user)
		serializer = CartFullPaymentSerializer(data=request.data)
		if not serializer.is_valid():
			return api_error(serializer.errors, error_code="VALIDATION_ERROR")

		raw_refs = [str(item or "").strip().upper() for item in serializer.validated_data["reference_numbers"]]
		reference_numbers: list[str] = []
		seen: set[str] = set()
		for ref in raw_refs:
			if not ref or ref in seen:
				continue
			seen.add(ref)
			reference_numbers.append(ref)

		stripe_session_id = serializer.validated_data["stripe_session_id"]
		try:
			payment_data = verify_stripe_checkout_session(
				stripe_session_id,
				expected_reference=reference_numbers[0],
				expected_purpose="cart_full_service_payment",
			)
		except ValueError as exc:
			return api_error(str(exc), error_code="INVALID_SIGNATURE", http_status=status.HTTP_400_BAD_REQUEST)

		meta_refs = [
			part.strip().upper()
			for part in str((payment_data.get("metadata") or {}).get("reference_numbers") or "").split(",")
			if part.strip()
		]
		if meta_refs and set(meta_refs) != set(reference_numbers):
			return api_error("Payment cart does not match these applications.", error_code="PAYMENT_MISMATCH", http_status=status.HTTP_400_BAD_REQUEST)

		applications = list(
			Application.objects.filter(customer_application_q(core_user), reference_number__in=reference_numbers).select_related("service")
		)
		if len(applications) != len(reference_numbers):
			return api_error("One or more applications were not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		actor = f"customer:{core_user.email or core_user.id}"
		serialized = []
		for app in applications:
			if app.payment_confirmed and app.full_payment_id == payment_data["payment_id"]:
				serialized.append(ApplicationSerializer(app).data)
				continue
			if app.full_payment_order_id and app.full_payment_order_id != stripe_session_id:
				return api_error(
					f"{app.reference_number}: Payment order does not match this application.",
					error_code="PAYMENT_MISMATCH",
					http_status=status.HTTP_400_BAD_REQUEST,
				)
			ok, reason = _application_ready_for_full_payment(app)
			if not ok and not (app.payment_confirmed or app.full_payment_status == "paid"):
				return api_error(f"{app.reference_number}: {reason}", error_code="CART_PAYMENT_BLOCKED", http_status=status.HTTP_400_BAD_REQUEST)
			app = _mark_application_full_payment_paid(
				app,
				payment_id=payment_data["payment_id"],
				stripe_session_id=stripe_session_id,
				actor=actor,
			)
			serialized.append(ApplicationSerializer(app).data)

		return api_success("Cart full payment verified successfully.", {"applications": serialized})


class PassportRenewalRequestSubmitAPIView(APIView):
	"""
	Legacy endpoint. Passport cases now use the early-assessment journey and
	catalog full-payment — never enter pending_quote.
	"""
	permission_classes = [permissions.IsAuthenticated]

	@transaction.atomic
	def post(self, request):
		core_user = get_or_create_core_user(request.user)
		serializer = PassportRenewalRequestSerializer(data=request.data)
		if not serializer.is_valid():
			return api_error(serializer.errors, error_code="VALIDATION_ERROR")

		reference_number = serializer.validated_data["reference_number"]
		application = Application.objects.filter(customer_application_q(core_user), reference_number=reference_number).select_related("service", "user", "created_by").first()
		if not application:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		if not _is_passport_renewal_application(application):
			return api_error("This endpoint is only available for Passport Renewal cases.", error_code="INVALID_SERVICE", http_status=status.HTTP_400_BAD_REQUEST)

		# Align with OCI: catalog fee + payment_pending (no quote wait).
		application = _apply_audit_snapshot(application)
		application.current_stage = "payment_pending"
		application.application_status = "payment_pending"
		application.kanban_stage = "PAYMENT_PENDING"
		application.save(
			update_fields=[
				"current_stage",
				"application_status",
				"kanban_stage",
				"updated_at",
			]
		)
		ActivityLog.objects.create(
			user=core_user,
			application=application,
			action_type="PASSPORT_RENEWAL_PAYMENT_READY",
			entity_type="application",
			entity_id=application.id,
			change_description="actor_type=CUSTOMER;legacy_request_endpoint=catalog_payment_pending",
		)

		case_reference = (application.file_number or application.reference_number or "").strip()
		masked_email = _mask_email(getattr(application.user, "email", ""))
		return api_success(
			"Passport renewal is ready for catalog payment.",
			{
				"reference_number": application.reference_number,
				"file_number": application.file_number,
				"case_reference": case_reference,
				"masked_email": masked_email,
				"quote_status": application.quote_status,
				"amount_due_pence": application.amount_due_pence,
				"current_stage": application.current_stage,
			},
		)


class PassportCaseQuoteDetailAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	def get(self, request, file_number):
		core_user = get_or_create_core_user(request.user)
		serializer = PassportCaseQuoteDetailSerializer(data={"file_number": file_number})
		if not serializer.is_valid():
			return api_error(serializer.errors, error_code="VALIDATION_ERROR")

		case_reference = serializer.validated_data["file_number"]
		application = _resolve_passport_case(case_reference)
		if not application or application.user_id != core_user.id or not _is_passport_renewal_application(application):
			return api_error("Case not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		return api_success(
			"Case quote details fetched successfully.",
			{
				"reference_number": application.reference_number,
				"file_number": application.file_number,
				"quoted_fee": str(Decimal(application.quoted_fee or 0).quantize(Decimal("0.01"))) if application.quoted_fee else None,
				"quote_status": application.quote_status,
			},
		)


class PassportRenewalQuoteDetailAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	def get(self, request):
		core_user = get_or_create_core_user(request.user)
		serializer = PassportRenewalQuoteDetailSerializer(data=request.query_params)
		if not serializer.is_valid():
			return api_error(serializer.errors, error_code="VALIDATION_ERROR")

		reference_number = serializer.validated_data["reference_number"]
		application = Application.objects.filter(customer_application_q(core_user), reference_number=reference_number).select_related("service", "user", "created_by").first()
		if not application or not _is_passport_renewal_application(application):
			return api_error("Case not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		quote_amount_pence = application.quote_amount_pence
		if quote_amount_pence is None and application.quoted_fee is not None:
			quote_amount_pence = to_minor_units(application.quoted_fee, _audit_currency())
		quoted_fee_major = str(to_major_units(quote_amount_pence, _audit_currency())) if quote_amount_pence is not None else None
		validity_days = 7
		if application.quote_set_at and application.quote_expires_at:
			validity_days = max((application.quote_expires_at - application.quote_set_at).days, 1)

		case_ref = (application.file_number or application.reference_number or "").strip()
		return api_success(
			"Quote details fetched successfully.",
			{
				"reference_number": application.reference_number,
				"file_number": application.file_number,
				"case_reference": case_ref,
				"quote_amount_pence": quote_amount_pence,
				"quoted_fee": quoted_fee_major,
				"quote_status": application.quote_status,
				"quote_notes": application.quote_notes or "",
				"quote_set_at": application.quote_set_at,
				"quote_expires_at": application.quote_expires_at,
				"masked_email": _mask_email(getattr(application.user, "email", "")),
				"validity_days": validity_days,
			},
		)


class AdminPassportRenewalSetQuoteAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated]

	@transaction.atomic
	def post(self, request, application_id):
		if not isinstance(getattr(request, "user", None), StaffUser) or request.user.role not in {"admin", "ops_manager"}:
			return api_error("Access denied for your role", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

		application = Application.objects.filter(id=application_id).select_related("service", "user").first()
		if not application:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		if not _is_passport_renewal_application(application):
			return api_error("This endpoint is only available for Passport Renewal cases.", error_code="INVALID_SERVICE", http_status=status.HTTP_400_BAD_REQUEST)

		# Passport uses catalog fee plans + early-assessment journey (same as OCI).
		return api_error(
			"Passport renewal no longer uses manual quotes. Fees come from the service catalog; move the case to Payment Pending.",
			error_code="PASSPORT_QUOTE_RETIRED",
			http_status=status.HTTP_410_GONE,
		)

class AdminPassportRenewalPendingQuotesAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated]

	def get(self, request):
		if not isinstance(getattr(request, "user", None), StaffUser) or request.user.role not in {"admin", "ops_manager"}:
			return api_error("Access denied for your role", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

		applications = (
			Application.objects.select_related("service", "user")
			.filter(service__service_type="passport_renewal", quote_status="PENDING_QUOTE")
			.order_by("created_at")
		)
		payload = []
		for application in applications:
			payload.append(
				{
					"application_id": application.id,
					"reference_number": application.reference_number,
					"file_number": application.file_number,
					"applicant_name": (f"{getattr(application.user, 'first_name', '')} {getattr(application.user, 'last_name', '')}".strip() or getattr(application.user, "email", "") or "Customer"),
					"quote_status": application.quote_status,
					"application_status": application.application_status,
					"created_at": application.created_at,
				}
			)

		return api_success("Pending passport renewal quotes fetched successfully.", payload)


class PassportRenewalQuoteCreateOrderAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	@transaction.atomic
	def post(self, request):
		core_user = get_or_create_core_user(request.user)
		serializer = PassportRenewalQuotePaymentSerializer(data=request.data)
		if not serializer.is_valid():
			return api_error(serializer.errors, error_code="VALIDATION_ERROR")

		reference_number = serializer.validated_data["reference_number"]
		application = Application.objects.filter(customer_application_q(core_user), reference_number=reference_number).select_related("service", "user", "created_by").first()
		if not application or not _is_passport_renewal_application(application):
			return api_error("Case not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		if application.quote_status == "EXPIRED":
			return api_error("Quote has expired.", error_code="QUOTE_EXPIRED", http_status=status.HTTP_400_BAD_REQUEST)
		if not application.quoted_fee and application.quote_amount_pence is None:
			return api_error("Quote is not ready yet.", error_code="QUOTE_NOT_READY", http_status=status.HTTP_400_BAD_REQUEST)
		if application.quote_status not in ["QUOTED", "QUOTE_ACCEPTED"]:
			return api_error("Quote is not ready for payment.", error_code="QUOTE_NOT_READY", http_status=status.HTTP_400_BAD_REQUEST)

		amount_pence = application.quote_amount_pence if application.quote_amount_pence is not None else to_minor_units(application.quoted_fee, _audit_currency())
		if amount_pence <= 0:
			return api_error("Quoted amount is invalid.", error_code="INVALID_QUOTE_AMOUNT")

		currency = _audit_currency()
		if application.full_payment_order_id and application.full_payment_status == "created":
			order_data = {
				"id": application.full_payment_order_id,
				"amount": amount_pence,
				"currency": currency,
				"receipt": f"passport-quote-{application.reference_number}",
			}
		else:
			success_url, cancel_url = build_stripe_return_urls(
				"/passport-renewal/pay",
				reference_number=application.reference_number,
				extra_query={"payment_kind": "passport-quote"},
			)
			try:
				order_data = create_stripe_checkout_session(
					amount_minor=amount_pence,
					currency=currency,
					product_name="FlyOCI Passport Renewal",
					metadata={
						"reference_number": application.reference_number,
						"purpose": "passport_renewal_quote_payment",
					},
					success_url=success_url,
					cancel_url=cancel_url,
					customer_email=core_user.email or "",
				)
			except ValueError as exc:
				return api_error(str(exc), error_code="PAYMENT_PROVIDER_ERROR", http_status=status.HTTP_502_BAD_GATEWAY)

			application.full_payment_order_id = order_data["id"]
			application.full_payment_status = "created"
			application.quote_status = "QUOTE_ACCEPTED"
			application.amount_due_pence = amount_pence
			application.save(update_fields=["full_payment_order_id", "full_payment_status", "quote_status", "amount_due_pence", "updated_at"])

		return api_success(
			"Passport quote payment order created successfully.",
			{
				"order": order_data,
				"checkout_url": order_data.get("url"),
				"publishable_key": settings.STRIPE_PUBLISHABLE_KEY,
				"key_id": settings.STRIPE_PUBLISHABLE_KEY,
				"currency": currency,
				"amount_pence": amount_pence,
				"amount_major": str(to_major_units(amount_pence, currency)),
				"reference_number": application.reference_number,
				"case_reference": (application.file_number or application.reference_number or "").strip(),
			},
			http_status=status.HTTP_201_CREATED,
		)


class PassportRenewalQuoteVerifyAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	@transaction.atomic
	def post(self, request):
		core_user = get_or_create_core_user(request.user)
		serializer = PassportRenewalQuotePaymentSerializer(data=request.data)
		if not serializer.is_valid():
			return api_error(serializer.errors, error_code="VALIDATION_ERROR")

		reference_number = serializer.validated_data["reference_number"]
		application = Application.objects.filter(customer_application_q(core_user), reference_number=reference_number).select_related("service", "user", "created_by").first()
		if not application or not _is_passport_renewal_application(application):
			return api_error("Case not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		if not application.quoted_fee and application.quote_amount_pence is None:
			return api_error("Quote is not ready yet.", error_code="QUOTE_NOT_READY", http_status=status.HTTP_400_BAD_REQUEST)

		stripe_session_id = serializer.validated_data.get("stripe_session_id")
		if not stripe_session_id:
			return api_error("Payment verification payload is incomplete.", error_code="VALIDATION_ERROR", http_status=status.HTTP_400_BAD_REQUEST)

		try:
			payment_data = verify_stripe_checkout_session(
				stripe_session_id,
				expected_reference=reference_number,
				expected_purpose="passport_renewal_quote_payment",
			)
		except ValueError as exc:
			return api_error(str(exc), error_code="INVALID_SIGNATURE", http_status=status.HTTP_400_BAD_REQUEST)

		if application.full_payment_order_id and application.full_payment_order_id != stripe_session_id:
			return api_error("Payment order does not match this case.", error_code="PAYMENT_MISMATCH", http_status=status.HTTP_400_BAD_REQUEST)

		application.full_payment_id = payment_data["payment_id"]
		application.full_payment_order_id = stripe_session_id
		application.full_payment_status = "paid"
		application.full_payment_paid_at = timezone.now()
		application.payment_confirmed = True
		application.payment_confirmed_at = timezone.now()
		application.quote_status = "PAID"
		application.current_stage = "in_preparation"
		application.application_status = "paid"
		# Resolve from docs — do not force Form Filling when upload is still pending.
		application.kanban_stage = None
		application.amount_due_pence = 0
		ActivityLog.objects.create(
			user=core_user,
			application=application,
			action_type="PASSPORT_RENEWAL_PAYMENT_CONFIRMED",
			entity_type="payment",
			entity_id=application.id,
			change_description="actor_type=CUSTOMER",
		)
		application.save(
			update_fields=[
				"full_payment_id",
				"full_payment_order_id",
				"full_payment_status",
				"full_payment_paid_at",
				"payment_confirmed",
				"payment_confirmed_at",
				"quote_status",
				"current_stage",
				"application_status",
				"kanban_stage",
				"amount_due_pence",
				"updated_at",
			]
		)
		_ensure_payment_confirmed_processing_task(application)
		_queue_payment_confirmed_upload_email(application)

		_send_application_email(
			application,
			subject=f"Payment Confirmed - Passport Renewal {(application.file_number or application.reference_number or '').strip()}",
			message=(
				f"Dear {(getattr(application.user, 'first_name', '') or 'Customer')},\n"
				"Payment received for your passport renewal.\n\n"
				f"File Number: {(application.file_number or application.reference_number or '').strip()}\n"
				f"Amount Paid: GBP {Decimal(application.quoted_fee or 0):.2f}\n\n"
				"Our team will now begin processing your application.\n"
				"We'll keep you updated via email and WhatsApp.\n\n"
				f"Track your application: {getattr(settings, 'FRONTEND_BASE_URL', 'http://localhost:3000').rstrip('/')}/track?case={quote(application.reference_number)}"
			),
				html_message=_render_email_html(
					title="Payment Confirmed - Passport Renewal",
					body_html=(
						f"<p>Dear {(getattr(application.user, 'first_name', '') or 'Customer')},</p>"
						"<p>Payment received for your passport renewal.</p>"
						f"<p><strong>File Number:</strong> {(application.file_number or application.reference_number or '').strip()}</p>"
						f"<p><strong>Amount Paid:</strong> GBP {Decimal(application.quoted_fee or 0):.2f}</p>"
						"<p>Our team will now begin processing your application. We'll keep you updated via email and WhatsApp.</p>"
					),
					cta_label="Track Application",
					cta_url=f"{getattr(settings, 'FRONTEND_BASE_URL', 'http://localhost:3000').rstrip('/')}/track?case={quote(application.reference_number)}",
				),
		)
		_notify_passport_quote_paid_ops(application)
		_upsert_admin_alert(
			key=f"passport:payment-received:{application.id}",
			alert_type="system",
			severity="medium",
			title="Passport renewal payment received",
			message=(
				f"Passport renewal payment received: {(application.file_number or application.reference_number or '').strip()} - "
				f"GBP {Decimal(application.quoted_fee or 0):.2f}. Ready for processing."
			),
			source_reference=application.reference_number,
			metadata={"application_id": application.id, "notify_roles": ["admin", "ops_manager"]},
		)
		resolve_passport_followup_alert(application)

		return api_success(
			"Passport quote payment verified successfully.",
			{
				"reference_number": application.reference_number,
				"quote_status": application.quote_status,
				"application_status": application.application_status,
				"current_stage": application.current_stage,
				"next_step_path": f"/dashboard/document-audit?reference={application.reference_number}&resume=1",
			},
		)


class PaymentCheckoutAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	@transaction.atomic
	def post(self, request):
		from core.country_pricing import resolve_service_fee_major

		core_user = get_or_create_core_user(request.user)
		reference_number = request.data.get("reference_number")
		if not reference_number:
			return api_error("reference_number is required.", error_code="VALIDATION_ERROR")

		app = Application.objects.filter(customer_application_q(core_user), reference_number=reference_number).select_related("service").first()
		if not app:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		# Never trust client-supplied service_fee — resolve server-side (country override → catalog).
		pricing_country = _application_pricing_country(app)
		service_fee, _source = resolve_service_fee_major(app.service, pricing_country)
		government_fee = Decimal(str(getattr(app.service, "government_fee", None) or "0")) if app.service else Decimal("0")
		# Prefer snapshot credit when assessment already paid; otherwise ignore client credit.
		if app.audit_fee_paid and app.audit_credit_pence:
			audit_credit = to_major_units(app.audit_credit_pence, _audit_currency())
		else:
			audit_credit = Decimal("0")
		discount_amount = Decimal("0")

		total_amount = service_fee + government_fee
		final_amount = total_amount - audit_credit - discount_amount

		order = Order.objects.create(
			application=app,
			order_number=generate_order_number(),
			service_fee=service_fee,
			government_fee=government_fee,
			audit_credit=audit_credit,
			total_amount=total_amount,
			discount_amount=discount_amount,
			final_amount=final_amount,
			order_status="pending",
		)

		return api_success(
			"Checkout session created successfully.",
			{
				"order": OrderSerializer(order).data,
				"payment_provider": "stripe",
				"payment_url": "",
			},
			http_status=status.HTTP_201_CREATED,
		)


class OrderListAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	def get(self, request):
		core_user = get_or_create_core_user(request.user)
		orders = Order.objects.filter(customer_application_related_q(core_user)).order_by("-created_at")
		return api_success("Orders fetched successfully.", OrderSerializer(orders, many=True).data)


class OrderDetailAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	def get(self, request, order_id):
		core_user = get_or_create_core_user(request.user)
		order = Order.objects.filter(customer_application_related_q(core_user), id=order_id).first()
		if not order:
			return api_error("Order not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		return api_success("Order fetched successfully.", OrderSerializer(order).data)


class SupportTicketListCreateAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	def get(self, request):
		core_user = get_or_create_core_user(request.user)
		tickets = SupportTicket.objects.filter(user=core_user).order_by("-created_at")
		return api_success("Tickets fetched successfully.", SupportTicketSerializer(tickets, many=True).data)

	def post(self, request):
		core_user = get_or_create_core_user(request.user)
		serializer = SupportTicketSerializer(data=request.data)
		if not serializer.is_valid():
			return api_error(serializer.errors, error_code="VALIDATION_ERROR")

		ticket = serializer.save(user=core_user)
		return api_success("Ticket created successfully.", SupportTicketSerializer(ticket).data, http_status=status.HTTP_201_CREATED)


class SupportTicketDetailAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	def get(self, request, ticket_id):
		core_user = get_or_create_core_user(request.user)
		ticket = SupportTicket.objects.filter(id=ticket_id, user=core_user).first()
		if not ticket:
			return api_error("Ticket not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		return api_success("Ticket fetched successfully.", SupportTicketSerializer(ticket).data)


class SupportTicketReplyAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	def post(self, request, ticket_id):
		core_user = get_or_create_core_user(request.user)
		ticket = SupportTicket.objects.filter(id=ticket_id, user=core_user).first()
		if not ticket:
			return api_error("Ticket not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		response_text = request.data.get("response", "").strip()
		if not response_text:
			return api_error("response is required.", error_code="VALIDATION_ERROR")

		ticket.response = response_text
		ticket.ticket_status = "in_progress"
		ticket.save(update_fields=["response", "ticket_status", "updated_at"])

		return api_success("Ticket reply saved successfully.", SupportTicketSerializer(ticket).data)


class PublicHomeAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def get(self, request):
		services = Service.objects.filter(is_active=True).order_by("service_name")[:6]
		testimonials = Testimonial.objects.filter(is_approved=True).order_by("-created_at")[:5]

		return api_success(
			"Home content fetched successfully.",
			{
				"services": ServiceSerializer(services, many=True).data,
				"testimonials": TestimonialSerializer(testimonials, many=True).data,
				"trust_badges": [
					"UK-based support",
					"Transparent fixed fees",
					"Secure document uploads",
					"WhatsApp & email updates",
				],
			},
		)


# ============================================
# COOKIE CONSENT API VIEWS
# ============================================

from django.utils import timezone
from datetime import timedelta

class CookieConsentView(APIView):
	"""
	Handle cookie consent tracking and retrieval.
	GET: Retrieve current user's cookie consent status
	POST: Create/update cookie consent preferences
	"""
	permission_classes = [permissions.AllowAny]

	def get_client_ip(self, request):
		"""Extract client IP address from request"""
		x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
		if x_forwarded_for:
			return x_forwarded_for.split(',')[0].strip()
		return request.META.get('REMOTE_ADDR')

	def get_user_agent(self, request):
		"""Extract user agent from request"""
		return request.META.get('HTTP_USER_AGENT', '')

	def get(self, request):
		"""Retrieve cookie consent for current user/IP"""
		try:
			user = request.user if request.user.is_authenticated else None
			ip_address = self.get_client_ip(request)

			# Try to get existing consent
			if user:
				consent = CookieConsent.objects.filter(user=user).first()
			else:
				consent = CookieConsent.objects.filter(ip_address=ip_address).order_by('-consent_date').first()

			if consent and not consent.is_expired:
				serializer = CookieConsentSerializer(consent)
				return api_success("Cookie consent retrieved successfully.", serializer.data)

			return api_success(
				"No active cookie consent found. Please provide consent.",
				{"status": "no_consent"}
			)

		except Exception as e:
			return api_error(f"Error retrieving cookie consent: {str(e)}")

	def post(self, request):
		"""Create or update cookie consent preferences"""
		try:
			serializer = CookieConsentCreateSerializer(data=request.data)
			if not serializer.is_valid():
				return api_error("Invalid data", error_code="VALIDATION_ERROR", details=serializer.errors)

			user = request.user if request.user.is_authenticated else None
			ip_address = self.get_client_ip(request)
			user_agent = self.get_user_agent(request)

			# Set expiration to 12 months from now
			expires_at = timezone.now() + timedelta(days=365)

			# Create or update consent record
			if user:
				consent, created = CookieConsent.objects.update_or_create(
					user=user,
					defaults={
						'status': serializer.validated_data['status'],
						'essential_accepted': serializer.validated_data['essential_accepted'],
						'analytics_accepted': serializer.validated_data['analytics_accepted'],
						'marketing_accepted': serializer.validated_data['marketing_accepted'],
						'preferences_accepted': serializer.validated_data['preferences_accepted'],
						'expires_at': expires_at,
						'page_url': serializer.validated_data.get('page_url', ''),
						'referred_from': serializer.validated_data.get('referred_from', ''),
						'user_agent': user_agent,
						'ip_address': ip_address,
					}
				)
			else:
				# For anonymous users, create new record (don't update)
				consent = CookieConsent.objects.create(
					user=None,
					ip_address=ip_address,
					user_agent=user_agent,
					status=serializer.validated_data['status'],
					essential_accepted=serializer.validated_data['essential_accepted'],
					analytics_accepted=serializer.validated_data['analytics_accepted'],
					marketing_accepted=serializer.validated_data['marketing_accepted'],
					preferences_accepted=serializer.validated_data['preferences_accepted'],
					expires_at=expires_at,
					page_url=serializer.validated_data.get('page_url', ''),
					referred_from=serializer.validated_data.get('referred_from', ''),
				)

			consent_serializer = CookieConsentSerializer(consent)
			return api_success(
				"Cookie consent saved successfully.",
				consent_serializer.data,
				status_code=201
			)

		except Exception as e:
			return api_error(f"Error saving cookie consent: {str(e)}")


class CookieConsentPolicyView(APIView):
	"""
	Serve cookie policy information as JSON.
	GET: Retrieve full cookie policy details
	"""
	permission_classes = [permissions.AllowAny]

	def get(self, request):
		"""Get cookie policy details"""
		policy = {
			"version": "1.0",
			"last_updated": "2026-03-30",
			"cookies": [
				{
					"name": "sessionid",
					"category": "Essential",
					"purpose": "Maintain user login session and authentication",
					"duration": "2 weeks or until logout",
					"type": "Session Cookie",
					"required": True,
					"description": "This cookie is necessary for the website to function properly. It stores your session information and enables you to stay logged in.",
				},
				{
					"name": "csrftoken",
					"category": "Essential",
					"purpose": "Prevent Cross-Site Request Forgery (CSRF) attacks",
					"duration": "Session lifetime",
					"type": "Security Token",
					"required": True,
					"description": "This cookie protects your account from unauthorized requests. It is essential for security.",
				},
			],
			"categories": {
				"essential": {
					"title": "Essential Cookies",
					"description": "Required for website functionality and security. Cannot be disabled.",
					"required": True,
				},
				"analytics": {
					"title": "Analytics Cookies",
					"description": "Help us understand how users interact with our website (currently not in use).",
					"required": False,
				},
				"marketing": {
					"title": "Marketing Cookies",
					"description": "Used to track advertising effectiveness and display personalized content.",
					"required": False,
				},
				"preferences": {
					"title": "Preference Cookies",
					"description": "Remember your preferences and choices to provide better service.",
					"required": False,
				},
			},
			"user_rights": [
				"You can delete cookies anytime through your browser settings",
				"You can accept or reject non-essential cookies",
				"You can use private/incognito browsing to avoid cookies",
				"You can withdraw consent at any time",
			],
			"contact": "privacy@flyoci.com",
		}
		return api_success("Cookie policy retrieved successfully.", policy)


class PublicTestimonialsAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def get(self, request):
		queryset = Testimonial.objects.filter(is_approved=True).order_by("-created_at")
		return api_success("Testimonials fetched successfully.", TestimonialSerializer(queryset, many=True).data)

	def post(self, request):
		serializer = TestimonialCreateSerializer(data=request.data)
		serializer.is_valid(raise_exception=True)

		application_reference = serializer.validated_data.pop("application_reference", "").strip()
		application = None

		if application_reference:
			application = Application.objects.filter(reference_number=application_reference).select_related("user").first()

		testimonial = serializer.save(
			application=application,
			user=getattr(application, "user", None),
			is_approved=True,
			approved_at=timezone.now(),
		)

		return api_success("Review submitted successfully.", TestimonialSerializer(testimonial).data, http_status=status.HTTP_201_CREATED)


class PublicFaqAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def get(self, request):
		faq_data = [
			{
				"question": "Are you a government website?",
				"answer": "No, FlyOCI is an independent private service provider.",
			},
			{
				"question": "Why is there a GBP 15 assessment fee?",
				"answer": "The assessment is an expert document pre-check. The fee is credited against eligible OCI service fees within 30 days.",
			},
		]
		return api_success("FAQs fetched successfully.", faq_data)


class PublicPricingAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def get(self, request):
		services = (
			Service.objects.filter(is_active=True)
			.select_related("category")
			.prefetch_related("fee_plans")
			.order_by("service_name")
		)
		return api_success("Pricing fetched successfully.", ServiceSerializer(services, many=True).data)


class TrackApplicationAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def get(self, request, reference_number):
		from core.evisa import find_application_by_case_id

		req_otp = request.query_params.get("otp", "").strip()
		app = find_application_by_case_id(reference_number, select_related=("service", "user"))
		if not app:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		denied = _tracking_access_denied(request, app, req_otp)
		if denied:
			return denied

		timeline = _build_tracking_timeline(app)
		kanban_stage = ApplicationListCreateAPIView.resolve_kanban_stage_for_app(app)
		latest_update = TRACK_LATEST_UPDATE_MESSAGES.get((app.current_stage or "").lower(), "Your application status has been updated.")
		has_doc_issue = Document.objects.filter(application=app, verification_status__in=["rejected", "needs_correction"]).exists()
		is_closed = (app.current_stage or "").lower() == "closed"
		latest_audit = app.audit_reports.order_by("-created_at").first()
		findings_payload = _latest_audit_findings_payload(app)
		correction_requested_at = latest_audit.audit_date if latest_audit and latest_audit.overall_status in {"needs_correction", "incomplete"} else None
		can_upload_missing_documents = bool(
			(
				app.current_stage == "correction_requested"
				or (app.audit_result == "amber" and app.current_stage in {"correction_requested", "audit_pending", "docs_received"})
				or app.current_stage in ["paid", "docs_received", "in_preparation"]
				or has_doc_issue
			)
			and app.audit_result != "red"
		)
		upload_url = _build_service_upload_url(app)
		service_type = (getattr(getattr(app, "service", None), "service_type", "") or "").strip().lower()
		is_evisa = (app.case_type or "").strip().lower() == "evisa" or service_type.startswith("evisa")
		case_id = (app.file_number or app.reference_number or "").strip()
		if is_evisa:
			payment_url = f"/indian-e-visa/payment?case={case_id}"
		else:
			payment_url = f"/dashboard/document-audit?reference={app.reference_number}&resume=1"

		return api_success(
			"Tracking data fetched successfully.",
			{
				"reference_number": app.reference_number,
				"file_number": app.file_number,
				"applicant_name": f"{app.user.first_name} {app.user.last_name}".strip() if app.user else "",
				"service": app.service.service_name if app.service else "",
				"status": app.application_status,
				"unified_status": _resolve_unified_status(app),
				"internal_status": (app.current_stage or "registered").upper(),
				"kanban_stage": kanban_stage,
				"audit_result": app.audit_result,
				"auditor_notes": app.auditor_notes,
				"findings": findings_payload,
				"flagged_documents": _normalize_flagged_documents(app),
				"correction_requested_at": correction_requested_at,
				"correction_resubmitted_at": app.correction_resubmitted_at,
				"amount_due_pence": app.amount_due_pence,
				"amount_due_major": str(to_major_units(app.amount_due_pence, _audit_currency())),
				"government_reference": app.reference_number if app.submission_date else None,
				"user_facing_status": "Completed" if is_closed else TRACK_STAGE_LABELS.get((app.current_stage or "registered").lower(), "Registered"),
				"latest_update": latest_update,
				"timeline": timeline,
				"actions": {
					"can_upload_missing_documents": can_upload_missing_documents,
					"upload_url": upload_url,
					"download_acknowledgement_available": bool(app.submission_date or app.completion_date),
					"acknowledgement_url": None,
					"can_pay_now": bool(app.audit_result == "green" and not app.payment_confirmed and app.amount_due_pence > 0),
					"payment_url": payment_url,
					"support_email": "support@flyoci.com",
					"support_whatsapp": "+442078086162",
				},
				"updated_at": app.updated_at,
			},
		)


class TrackDocumentsAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def get(self, request, reference_number):
		from core.evisa import find_application_by_case_id

		req_otp = request.query_params.get("otp", "").strip()
		app = find_application_by_case_id(reference_number, select_related=("user",))
		if not app:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		denied = _tracking_access_denied(request, app, req_otp)
		if denied:
			return denied

		docs = Document.objects.filter(application=app).values(
			"id", "document_type", "verification_status", "upload_date", "updated_at"
		)
		return api_success("Tracking documents fetched successfully.", list(docs))


class TrackTimelineAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def get(self, request, reference_number):
		from core.evisa import find_application_by_case_id

		req_otp = request.query_params.get("otp", "").strip()
		app = find_application_by_case_id(reference_number, select_related=("user", "service"))
		if not app:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		denied = _tracking_access_denied(request, app, req_otp)
		if denied:
			return denied

		timeline = _build_tracking_timeline(app)
		return api_success("Timeline fetched successfully.", timeline)


class ContactFormAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def post(self, request):
		from core.recaptcha import captcha_error_response

		captcha_fail = captcha_error_response(request)
		if captcha_fail:
			return captcha_fail

		required_fields = ["name", "email", "message"]
		missing = [field for field in required_fields if not request.data.get(field)]
		if missing:
			return api_error(f"Missing required fields: {', '.join(missing)}", error_code="VALIDATION_ERROR")

		return api_success(
			"Contact form submitted successfully.",
			{
				"name": request.data.get("name"),
				"email": request.data.get("email"),
				"country": request.data.get("country", ""),
				"service_needed": request.data.get("service_needed", ""),
			},
			http_status=status.HTTP_201_CREATED,
		)




###### SEARCH API


from rest_framework.views import APIView
from rest_framework.response import Response
from django.db.models import Q

class AdminSearchAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]

    allowed_staff_roles = [
        "admin",
        "ops_manager",
        "case_processor",
        "reviewer",
        "support_agent",
    ]

    def get(self, request):
        q = request.query_params.get("q", "").strip()

        if len(q) < 2:
            return Response({
                "status": "success",
                "data": {
                    "cases": [],
                    "customers": [],
                    "leads": []
                }
            })

        # ---------------- CASES ----------------
        cases_qs = Application.objects.filter(
            Q(reference_number__icontains=q) |
            Q(user__email__icontains=q) |
            Q(user__first_name__icontains=q) |
            Q(user__last_name__icontains=q) |
            Q(service__service_name__icontains=q)
        ).select_related("user", "service")[:8]

        cases = [
            {
                "id": c.id,
                "reference_number": c.reference_number,
                "customer_name": f"{c.user.first_name} {c.user.last_name}".strip(),
                "email": c.user.email,
                "application_status": c.application_status,
                "service_name": c.service.service_name,
                "created_at": c.created_at,
            }
            for c in cases_qs
        ]

        # ---------------- CUSTOMERS ----------------
        customers_qs = User.objects.filter(
            Q(email__icontains=q) |
            Q(first_name__icontains=q) |
            Q(last_name__icontains=q) |
            Q(phone_number__icontains=q)
        )[:8]

        customers = [
            {
                "id": u.id,
                "full_name": f"{u.first_name} {u.last_name}".strip(),
                "email": u.email,
                "phone": u.phone_number,
                "role": u.role,
            }
            for u in customers_qs
        ]

        # ---------------- LEADS ----------------
        leads_qs = Lead.objects.filter(
            Q(full_name__icontains=q) |
            Q(email__icontains=q) |
            Q(phone__icontains=q)
        )[:8]

        leads = [
            {
                "id": l.id,
                "full_name": l.full_name,
                "email": l.email,
                "phone": l.phone,
                "status": l.status,
                "created_at": l.created_at,
            }
            for l in leads_qs
        ]

        return Response({
            "status": "success",
            "data": {
                "cases": cases,
                "customers": customers,
                "leads": leads,
            }
        })


from rest_framework.views import APIView
from rest_framework.response import Response

class AdminCustomerDetailAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]

    allowed_staff_roles = [
        "admin",
        "ops_manager",
        "case_processor",
        "reviewer",
        "support_agent",
    ]

    def get(self, request, id):
        user = User.objects.filter(id=id).first()

        if not user:
            return Response({"error": "Customer not found"}, status=404)

        return Response({
            "data": {
                "id": user.id,
                "first_name": user.first_name,
                "last_name": user.last_name,
                "email": user.email,
                "phone_number": user.phone_number,
                "role": user.role,
            }
        })


class ComboPaymentCreateOrderAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	@transaction.atomic
	def post(self, request):
		core_user = get_or_create_core_user(request.user)
		reference_number = request.data.get("reference_number")
		if not reference_number:
			return api_error("reference_number is required.", error_code="VALIDATION_ERROR")

		combo_group = (
			ComboGroup.objects.select_for_update()
			.filter(
				Q(user=core_user)
				| Q(applications__created_by=core_user)
				| Q(applications__user=core_user),
				reference_number=reference_number,
			)
			.distinct()
			.first()
		)
		if not combo_group:
			return api_error("Combo not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		applications = Application.objects.filter(combo_group=combo_group)
		if not applications.exists():
			return api_error("This combo has no valid applications.", error_code="NO_APPLICATIONS", http_status=status.HTTP_400_BAD_REQUEST)

		if combo_group.payment_confirmed:
			return api_error("Combo payment already verified.", error_code="ALREADY_PAID")

		currency = _audit_currency()
		
		# Reuse pending session if available
		if combo_group.payment_order_id and combo_group.full_payment_status == "created":
			order_data = {
				"id": combo_group.payment_order_id,
				"amount": combo_group.total_amount_pence,
				"currency": currency,
				"receipt": f"combo-{reference_number}",
			}
		else:
			success_url, cancel_url = build_stripe_return_urls(
				"/dashboard/combo-success",
				reference_number=reference_number,
				extra_query={"payment_kind": "combo", "resume": "1"},
			)
			
			try:
				any_express = any(_application_is_express(app) for app in applications)
				order_data = create_stripe_checkout_session(
					amount_minor=combo_group.total_amount_pence,
					currency=currency,
					product_name="FlyOCI Express Combo Service Payment" if any_express else "FlyOCI Combo Service Payment",
					metadata={
						"reference_number": reference_number,
						"purpose": "combo_payment",
						"is_express": "1" if any_express else "0",
					},
					success_url=success_url,
					cancel_url=cancel_url,
					customer_email=core_user.email or "",
				)
			except ValueError as exc:
				return api_error(str(exc), error_code="PAYMENT_PROVIDER_ERROR", http_status=status.HTTP_502_BAD_GATEWAY)

			combo_group.payment_order_id = order_data["id"]
			combo_group.full_payment_status = "created"
			combo_group.save(update_fields=["payment_order_id", "full_payment_status"])

		response_data = {
			"order": order_data,
			"checkout_url": order_data.get("url"),
			"publishable_key": settings.STRIPE_PUBLISHABLE_KEY,
			"key_id": settings.STRIPE_PUBLISHABLE_KEY,
			"currency": currency,
			"amount_pence": combo_group.total_amount_pence,
			"amount_major": str(to_major_units(combo_group.total_amount_pence, currency)),
			"reference_number": reference_number,
		}
		return api_success("Combo payment order created successfully.", response_data, http_status=status.HTTP_201_CREATED)


class ComboLatestUnpaidAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	def get(self, request):
		core_user = get_or_create_core_user(request.user)
		combo_group = (
			ComboGroup.objects
			.filter(
				Q(user=core_user)
				| Q(applications__created_by=core_user)
				| Q(applications__user=core_user),
				payment_confirmed=False,
			)
			.prefetch_related("applications")
			.order_by("-created_at")
			.distinct()
			.first()
		)
		if not combo_group:
			return api_error(
				"No unpaid combo was found.",
				error_code="NOT_FOUND",
				http_status=status.HTTP_404_NOT_FOUND,
			)

		return api_success(
			"Latest unpaid combo fetched successfully.",
			{
				"combo_reference_number": combo_group.reference_number,
				"application_references": list(
					combo_group.applications.values_list("reference_number", flat=True)
				),
				"payment_confirmed": combo_group.payment_confirmed,
				"payment_order_id": combo_group.payment_order_id or None,
			},
		)


class ComboPaymentVerifyAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	@transaction.atomic
	def post(self, request):
		core_user = get_or_create_core_user(request.user)
		reference_number = request.data.get("reference_number")
		stripe_session_id = request.data.get("stripe_session_id")
		
		if not reference_number or not stripe_session_id:
			return api_error("reference_number and stripe_session_id are required.", error_code="VALIDATION_ERROR")
		
		combo_group = (
			ComboGroup.objects.select_for_update()
			.filter(
				Q(user=core_user)
				| Q(applications__created_by=core_user)
				| Q(applications__user=core_user),
				reference_number=reference_number,
			)
			.distinct()
			.first()
		)
		if not combo_group:
			return api_error("Combo not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		try:
			payment_data = verify_stripe_checkout_session(
				stripe_session_id,
				expected_reference=reference_number,
				expected_purpose="combo_payment",
			)
		except ValueError as exc:
			return api_error(str(exc), error_code="INVALID_SIGNATURE", http_status=status.HTTP_400_BAD_REQUEST)

		applications = Application.objects.filter(combo_group=combo_group)

		if combo_group.payment_confirmed:
			return api_success("Combo payment already verified.", {
				"combo_reference_number": combo_group.reference_number,
				"application_references": [app.reference_number for app in applications],
				"payment_confirmed": True,
			})

		if payment_data["amount_total"] != combo_group.total_amount_pence:
			return api_error("Payment amount does not match combo total.", error_code="PAYMENT_MISMATCH", http_status=status.HTTP_400_BAD_REQUEST)

		for application in applications:
			if (application.application_status or "").strip().lower() == "rejected" or (application.current_stage or "").strip().lower() == "closed":
				return api_error(f"Cannot verify payment: Component application {application.reference_number} is rejected or closed.", error_code="CASE_REJECTED", http_status=status.HTTP_400_BAD_REQUEST)

		combo_group.payment_confirmed = True
		combo_group.save(update_fields=["payment_confirmed"])
		
		for application in applications:
			application = _apply_audit_snapshot(application)
			has_documents = (
				Document.objects.filter(application=application)
				.exclude(file_path__isnull=True)
				.exclude(file_path="")
				.exists()
			)
			application.full_payment_id = payment_data["payment_id"]
			application.full_payment_order_id = stripe_session_id
			application.full_payment_status = "paid"
			application.payment_confirmed = True
			application.payment_confirmed_at = timezone.now()
			application.current_stage = "in_preparation" if has_documents else "paid"
			application.application_status = "paid"
			application.kanban_stage = None
			application.amount_due_pence = 0
			_append_audit_log(
				application,
				action="full_payment_verified",
				actor=f"customer:{core_user.email or core_user.id}",
			)
			application.save(
				update_fields=[
					"full_payment_id",
					"full_payment_status",
					"payment_confirmed",
					"payment_confirmed_at",
					"current_stage",
					"application_status",
					"full_payment_order_id",
					"audit_logs",
					"kanban_stage",
					"amount_due_pence",
					"updated_at",
				]
			)
			_ensure_payment_confirmed_processing_task(application)
			_queue_payment_confirmed_upload_email(application)

		return api_success(
			"Combo payment verified successfully.",
			{
				"combo_reference_number": combo_group.reference_number,
				"application_references": [app.reference_number for app in applications],
			}
		)
