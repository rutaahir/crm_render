from datetime import datetime, timedelta
import base64
import hashlib
from decimal import Decimal
import calendar
import logging
from urllib.parse import quote
from pathlib import Path
import secrets
import random
from uuid import uuid4

from django.contrib.auth import authenticate
from django.contrib.auth.models import User as AuthUser
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.cache import cache
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Avg, Count, Max, Sum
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
	OrderSerializer,
	RegisterSerializer,
	ServiceSerializer,
	StaffAdminLoginSerializer,
	StaffUserCreateSerializer,
	StaffUserPublicSerializer,
	StaffUserUpdateSerializer,
	SupportTicketSerializer,
	TestimonialSerializer,
)
from core.models import (
	Application,
	AuditFinding,
	AuditReport,
	CookieConsent,
	Document,
	Order,
	Lead,
	Service,
	StaffAuditLog,
	StaffLoginAttempt,
	StaffUser,
	SupportTicket,
	Testimonial,
	User,
	TeamPerformance,
)
from core.razorpay_helper import create_razorpay_order, to_major_units, to_minor_units, verify_razorpay_signature
from core.auth import FlexibleApplicationJWTAuthentication, IdleTimeoutJWTAuthentication, StaffJWTAuthentication, StaffRolePermission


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

STAFF_MAX_FAILED_ATTEMPTS = 5
STAFF_LOCKOUT_MINUTES = 30
STAFF_RESET_LINK_EXPIRY_MINUTES = 30

TRACK_STAGE_LABELS = {
	"registered": "Registered",
	"email_confirmed": "Email Confirmed",
	"paid": "Payment Confirmed",
	"audit_pending": "Audit Pending",
	"docs_received": "Documents Received",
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
	"audit_pending": "Audit is pending review by our team.",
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


def _audit_fee_pence() -> int:
	return max(int(getattr(settings, "AUDIT_FEE_PENCE", 1500)), 0)


def _build_document_access_url(request, document_id: int, has_file_path: bool) -> str:
	if not has_file_path:
		return ""
	return request.build_absolute_uri(f"/api/documents/{document_id}/file/")


def _resolve_document_full_path(file_path: str) -> Path:
	normalized = (file_path or "").replace("\\", "/").strip().lstrip("/")
	if not normalized:
		return Path("")

	if normalized.startswith("media/"):
		normalized = f"uploads/{normalized[len('media/') :]}"

	candidate = (settings.BASE_DIR / normalized).resolve()
	if candidate.exists():
		return candidate

	if normalized.startswith("uploads/"):
		fallback = (Path(settings.MEDIA_ROOT) / normalized[len("uploads/") :]).resolve()
	else:
		fallback = (Path(settings.MEDIA_ROOT) / normalized).resolve()

	return fallback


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

	if service_type in {"new_oci", "oci_renewal", "oci_update", "document_audit"}:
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
				"document_name": document.document_name if document and document.document_name else _audit_document_label(document_type),
				"description": document.document_name if document and document.document_name else f"{_audit_document_label(document_type)} for review.",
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
				"document_name": document.document_name if document.document_name else _audit_document_label(document.document_type),
				"description": document.document_name if document.document_name else _audit_document_label(document.document_type),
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


def _apply_audit_snapshot(application: Application) -> Application:
	if not application.audit_fee_pence:
		application.audit_fee_pence = _audit_fee_pence()
	if not application.service_total_pence and application.service_id:
		application.service_total_pence = to_minor_units(application.service.total_fee, _audit_currency())
	if application.audit_skipped:
		application.audit_credit_pence = 0
	elif application.audit_fee_paid:
		application.audit_credit_pence = min(application.audit_fee_pence, application.service_total_pence)
	else:
		application.audit_credit_pence = 0
	application.amount_due_pence = max(application.service_total_pence - application.audit_credit_pence, 0)
	application.save(
		update_fields=[
			"audit_fee_pence",
			"service_total_pence",
			"audit_credit_pence",
			"amount_due_pence",
			"updated_at",
		]
	)
	return application


def _get_audit_report(application: Application) -> AuditReport:
	report = AuditReport.objects.filter(application=application).order_by("-created_at").first()
	if report:
		return report

	return AuditReport.objects.create(
		application=application,
		audit_status="pending",
		overall_status="incomplete",
		audit_fee=to_major_units(application.audit_fee_pence or _audit_fee_pence(), _audit_currency()),
	)


def _save_audit_document(application: Application, uploaded_file, document_type: str, document_name: str = "") -> Document:
	file_name = Path(uploaded_file.name).name
	resolved_document_name = (document_name or "").strip() or file_name or _audit_document_label(document_type)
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
	return f"login_otp:{email}"


def _login_otp_draft_cache_key(email: str) -> str:
	return f"login_otp_draft:{email}"


def _generate_numeric_otp() -> str:
	return f"{random.randint(100000, 999999)}"


def _generate_secure_password() -> str:
	return f"{secrets.token_urlsafe(24)}Aa1!"


def _send_application_email(application: Application, subject: str, message: str, html_message: str = "") -> None:
	recipient = (getattr(application.user, "email", "") or "").strip()
	if not recipient:
		return

	try:
		send_mail(
			subject=subject,
			message=message,
			from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
			recipient_list=[recipient],
			html_message=(html_message or None),
			fail_silently=not settings.DEBUG,
		)
	except Exception as exc:
		logger.warning("Failed to send application email for %s: %s", application.reference_number, exc)
		# Do not fail API flows on SMTP issues.
		return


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
	frontend_base = getattr(settings, "FRONTEND_BASE_URL", "http://localhost:3000").rstrip("/")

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
			fail_silently=not settings.DEBUG,
		)
	except Exception as exc:
		logger.warning("Failed to notify staff for re-upload %s: %s", application.reference_number, exc)


def _send_payment_reminder_email(application: Application) -> None:
	frontend_base = getattr(settings, "FRONTEND_BASE_URL", "http://localhost:3000").rstrip("/")
	amount_due_major = to_major_units(application.amount_due_pence or 0, _audit_currency())
	_send_application_email(
		application,
		subject="FlyOCI - Complete Your Payment",
		message=(
			f"Amount due: GBP {amount_due_major}\n"
			f"Pay now: {frontend_base}/dashboard"
		),
		html_message=(
			f"<p>Amount due: <strong>GBP {amount_due_major}</strong></p>"
			f"<p><a href=\"{frontend_base}/dashboard\">Pay Now</a></p>"
		),
	)


def _send_upload_reminder_email(application: Application) -> None:
	frontend_base = getattr(settings, "FRONTEND_BASE_URL", "http://localhost:3000").rstrip("/")
	_send_application_email(
		application,
		subject="FlyOCI - Upload Your Documents",
		message=(
			"Payment confirmed. Please upload your required documents to continue.\n"
			f"Upload now: {frontend_base}/dashboard"
		),
		html_message=(
			"<p>Payment confirmed. Please upload your required documents to continue.</p>"
			f"<p><a href=\"{frontend_base}/dashboard\">Upload Documents</a></p>"
		),
	)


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


def _build_service_upload_url(app: Application) -> str:
	service_type = (getattr(getattr(app, "service", None), "service_type", "") or "").strip().lower()
	if service_type.startswith("evisa"):
		return f"/indian-e-visa/upload?case={quote(app.file_number or app.reference_number)}"
	return f"/dashboard/document-audit?reference={quote(app.reference_number)}&resume=1"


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
	missing: list[dict] = []
	matched: list[dict] = []

	for flagged in flagged_documents:
		doc_type = (flagged.get("document_type") or "").strip().lower()
		doc_name = (flagged.get("document_name") or "").strip().lower()
		queryset = app.documents.all()
		if doc_type:
			queryset = queryset.filter(document_type__iexact=doc_type)
		elif doc_name:
			queryset = queryset.filter(document_name__iexact=doc_name)

		latest_doc = queryset.order_by("-upload_date").first()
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


def _resolve_unified_status(app: Application) -> str:
	current_stage = (app.current_stage or "").strip().lower()
	application_status = (app.application_status or "").strip().lower()
	audit_result = (app.audit_result or "").strip().lower()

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


def generate_reference_number():
	prefix = timezone.now().strftime("FO-%Y%m")
	latest = Application.objects.filter(reference_number__startswith=prefix).aggregate(Max("id"))["id__max"]
	seq = (latest or 0) + 1
	return f"{prefix}-{seq:05d}"


def generate_order_number():
	prefix = timezone.now().strftime("ORD-%Y%m")
	latest = Order.objects.filter(order_number__startswith=prefix).aggregate(Max("id"))["id__max"]
	seq = (latest or 0) + 1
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
		email = request.data.get("email", "").strip()

		if not email:
			return api_error("Email is required.", error_code="VALIDATION_ERROR")
		if not AuthUser.objects.filter(email=email).exists():
			return api_error("Email not found. Please sign up first.", error_code="USER_NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		otp = _generate_numeric_otp()
		cache.set(_login_otp_cache_key(email), otp, timeout=SIGNUP_OTP_EXPIRY_MINUTES * 60)

		try:
			send_mail(
				subject="FlyOCI Login OTP",
				message=f"Your FlyOCI login OTP is {otp}. It expires in {SIGNUP_OTP_EXPIRY_MINUTES} minutes.",
				from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
				recipient_list=[email],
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

		cached_otp = cache.get(_login_otp_cache_key(email))
		if not cached_otp:
			return api_error("OTP expired or not requested.", error_code="OTP_EXPIRED", http_status=status.HTTP_400_BAD_REQUEST)
		if otp != cached_otp:
			return api_error("Invalid OTP.", error_code="INVALID_OTP", http_status=status.HTTP_400_BAD_REQUEST)

		auth_user = AuthUser.objects.filter(email=email).first()
		if not auth_user:
			return api_error("Email not found. Please sign up first.", error_code="USER_NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		refresh = RefreshToken.for_user(auth_user)
		auth_user.last_login = timezone.now()
		auth_user.save(update_fields=["last_login"])
		
		# Update last_activity on custom User model to reset idle timeout
		core_user = User.objects.filter(email=email).first()
		if core_user:
			core_user.last_activity = timezone.now()
			core_user.save(update_fields=["last_activity"])
		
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
	lifetime = timedelta(minutes=30)


class StaffRefreshToken(RefreshToken):
	lifetime = timedelta(hours=8)
	access_token_class = StaffAccessToken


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
		action="login",
		target=f"username:{(email or '').strip().lower()}|status:{'success' if success else 'failed'}",
		ip_address=ip_address,
	)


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


def _log_staff_audit_action(staff_user: StaffUser | None, action: str, target: str = "", ip_address: str | None = None) -> None:
	StaffAuditLog.objects.create(
		staff_user=staff_user,
		action=action,
		target=target,
		ip_address=ip_address,
	)


def _issue_staff_tokens(staff_user: StaffUser) -> dict:
	refresh = StaffRefreshToken()
	refresh["staff_user_id"] = staff_user.id
	refresh["username"] = staff_user.username
	refresh["email"] = staff_user.email
	refresh["role"] = staff_user.role
	refresh["user_type"] = "staff"

	access = refresh.access_token
	access["staff_user_id"] = staff_user.id
	access["username"] = staff_user.username
	access["email"] = staff_user.email
	access["role"] = staff_user.role
	access["user_type"] = "staff"

	return {
		"access": str(access),
		"refresh": str(refresh),
	}


class AdminLoginAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def post(self, request):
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

		if not staff_user.check_password(password):
			_log_staff_login_attempt(username, ip_address, False)
			return api_error("Invalid credentials.", error_code="INVALID_CREDENTIALS", http_status=status.HTTP_401_UNAUTHORIZED)

		if not staff_user.is_active:
			# Temporary behavior: allow login to reactivate deactivated account.
			staff_user.is_active = True

		staff_user.last_login = timezone.now()
		staff_user.last_login_ip = ip_address
		update_fields = ["last_login", "last_login_ip"]
		if staff_user.is_active:
			update_fields.append("is_active")
		staff_user.save(update_fields=update_fields)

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
				},
				"tokens": tokens,
				"token_expiry": {
					"access_minutes": 30,
					"refresh_hours": 8,
				},
			},
		)


def _creator_can_assign_role(creator_role: str, target_role: str) -> bool:
	return creator_role == "admin"


class AdminStaffCreateAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [StaffRolePermission]
	allowed_staff_roles = ["admin"]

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
	allowed_staff_roles = ["admin"]

	def get(self, request):
		queryset = StaffUser.objects.all().order_by("-created_at")
		return api_success("Staff users fetched successfully.", StaffUserPublicSerializer(queryset, many=True).data)


class AdminStaffUpdateAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [StaffRolePermission]
	allowed_staff_roles = ["admin"]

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
		if "email" in validated:
			staff_user.email = validated["email"]
		if "phone" in validated:
			staff_user.phone = validated["phone"].strip()
		if "role" in validated:
			staff_user.role = validated["role"]
		if "is_active" in validated:
			staff_user.is_active = validated["is_active"]

		staff_user.save(update_fields=["full_name", "email", "phone", "role", "is_active"])
		if "role" in validated and role_before != staff_user.role:
			_log_staff_audit_action(
				staff_user=request.user,
				action="changed_role",
				target=f"staff_id:{staff_user.id}|from:{role_before}|to:{staff_user.role}",
				ip_address=ip_address,
			)
		if any(field in validated for field in ["full_name", "email", "phone", "is_active"]):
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


class StaffForgotPasswordRequestAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def post(self, request):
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


class AdminDashboardOverviewAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [StaffRolePermission]
	allowed_staff_roles = ["admin", "ops_manager", "case_processor", "reviewer", "support_agent"]

	def get(self, request):
		viewer_role = getattr(request.user, "role", "")
		is_admin_viewer = viewer_role == "admin"
		today = timezone.localdate()
		seven_days_ago = today - timedelta(days=6)

		total_leads = Lead.objects.count()
		todays_leads = Lead.objects.filter(created_at__date=today).count()
		converted_leads = Lead.objects.filter(status="converted").count()
		conversion_pct = round((converted_leads / total_leads) * 100, 1) if total_leads else 0.0

		paid_orders = Order.objects.filter(order_status="paid")
		revenue_today = paid_orders.filter(created_at__date=today).aggregate(total=Sum("final_amount"))["total"] or Decimal("0")
		pending_payments = Order.objects.filter(order_status="pending").aggregate(total=Sum("final_amount"))["total"] or Decimal("0")
		avg_ticket_size = paid_orders.aggregate(avg=Avg("final_amount"))["avg"] or Decimal("0")

		daily_rows = (
			paid_orders.filter(created_at__date__gte=seven_days_ago)
			.annotate(day=TruncDate("created_at"))
			.values("day")
			.annotate(total=Sum("final_amount"))
		)
		daily_map = {row["day"]: float(row["total"] or 0) for row in daily_rows}
		daily_revenue = []
		for offset in range(7):
			date_value = seven_days_ago + timedelta(days=offset)
			actual = round(daily_map.get(date_value, 0.0), 2)
			expected = round(actual * 1.05, 2) if actual else 0.0
			daily_revenue.append(
				{
					"day": date_value.strftime("%a"),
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
			paid_orders.filter(created_at__date__gte=month_starts[0])
			.annotate(month=TruncMonth("created_at"))
			.values("month")
			.annotate(total=Sum("final_amount"))
		)
		monthly_map = {row["month"].date().replace(day=1): float(row["total"] or 0) for row in monthly_rows if row["month"]}
		monthly_revenue = [
			{
				"month": calendar.month_abbr[m.month],
				"revenue": round(monthly_map.get(m, 0.0), 2),
			}
			for m in month_starts
		]

		service_rows = (
			paid_orders.values("application__service__service_name")
			.annotate(total=Sum("final_amount"))
			.order_by("-total")
		)
		service_total = sum(float(row["total"] or 0) for row in service_rows)
		service_revenue_breakdown = []
		for row in service_rows[:4]:
			service_name = row.get("application__service__service_name") or "Other"
			service_value = float(row.get("total") or 0)
			share = round((service_value / service_total) * 100, 1) if service_total else 0
			service_revenue_breakdown.append({"name": service_name, "value": share})

		pipeline_rows = Application.objects.values("current_stage").annotate(total=Count("id"))
		pipeline_map = {row["current_stage"]: row["total"] for row in pipeline_rows}
		pipeline_stage_labels = [
			("Lead", "registered"),
			("Audit", "docs_received"),
			("Payment", "payment_pending"),
			("Document Upload", "docs_received"),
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
					"openCases": open_cases if open_cases else pipeline_map.get(stage_key, 0),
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

		staff_rows = StaffUser.objects.filter(is_active=True)
		if not is_admin_viewer:
			staff_rows = staff_rows.exclude(role="admin")
		staff_rows = staff_rows.order_by("full_name")
		staff_members = [
			{
				"id": row.id,
				"name": row.full_name,
				"initials": "".join([part[:1].upper() for part in row.full_name.split()[:2]]) or row.username[:2].upper(),
				"role": row.get_role_display(),
				"assigned": 0,
				"completed": 0,
				"pending": 0,
				"avgTime": "0h 00m",
				"slaBreach": 0,
				"accuracy": 0,
				"auditsPassed": 0,
				"auditsFailed": 0,
				"loadStatus": "Active" if row.is_active else "Inactive",
			}
			for row in staff_rows
		]

		top_service = service_revenue_breakdown[0]["name"] if service_revenue_breakdown else "N/A"
		revenue_total = paid_orders.aggregate(total=Sum("final_amount"))["total"] or Decimal("0")
		service_fee_total = paid_orders.aggregate(total=Sum("service_fee"))["total"] or Decimal("0")
		profitability_pct = round((float(service_fee_total) / float(revenue_total)) * 100, 1) if revenue_total else 0
		cost_per_acquisition = round((float(revenue_total) / converted_leads), 2) if converted_leads else 0

		payload = {
			"kpi_snapshot": {
				"total_leads": total_leads,
				"todays_leads": todays_leads,
				"converted": converted_leads,
				"conversion": f"{conversion_pct}%",
				"revenue_today": float(revenue_today),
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
				"revenue_per_service": " | ".join([f"{item['name']} {item['value']}%" for item in service_revenue_breakdown]) or "N/A",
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
			"failed_logins": failed_logins,
			"access_logs": access_logs,
		}

		return api_success("Admin dashboard overview fetched successfully.", payload)


class CheckUserExistsAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def post(self, request):
		email = request.data.get("email", "").strip()
		if not email:
			return api_error("Email is required.", error_code="VALIDATION_ERROR")

		exists = AuthUser.objects.filter(email=email).exists()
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
                    "country": core_user.country,
                    "phone_number": core_user.phone_number,
                } if core_user else None,
            },
        )
class RequestForgotPasswordOTPAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def post(self, request):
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
		queryset = Service.objects.filter(is_active=True).order_by("service_name")
		return api_success("Services fetched successfully.", ServiceSerializer(queryset, many=True).data)


class ServiceDetailAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def get(self, request, service_id):
		service = Service.objects.filter(id=service_id, is_active=True).first()
		if not service:
			return api_error("Service not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		return api_success("Service fetched successfully.", ServiceSerializer(service).data)


class ApplicationListCreateAPIView(APIView):
	authentication_classes = [FlexibleApplicationJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated]

	KANBAN_STAGE_VALUES = {
		"NEW_LEAD",
		"AUDIT_PENDING",
		"AUDIT_COMPLETED",
		"DOCUMENTS_REQUIRED",
		"PAYMENT_PENDING",
		"DOCUMENT_UPLOAD_PENDING",
		"FORM_FILLING",
		"REVIEW_PENDING",
		"READY_FOR_SUBMISSION",
		"SUBMITTED",
		"DELIVERED",
	}

	KANBAN_TO_BACKEND_STAGE = {
		"NEW_LEAD": "registered",
		"AUDIT_PENDING": "audit_pending",
		"AUDIT_COMPLETED": "in_preparation",
		"DOCUMENTS_REQUIRED": "correction_requested",
		"PAYMENT_PENDING": "payment_pending",
		"UPLOAD_PENDING": "docs_received",
		"DOCUMENT_UPLOAD_PENDING": "docs_received",
		"FORM_FILLING": "in_preparation",
		"REVIEW_PENDING": "in_preparation",
		"READY_FOR_SUBMISSION": "in_preparation",
		"SUBMITTED": "submitted",
		"DELIVERED": "closed",
	}

	BACKEND_TO_KANBAN_STAGE = {
		"registered": "NEW_LEAD",
		"email_confirmed": "PAYMENT_PENDING",
		"payment_pending": "PAYMENT_PENDING",
		"paid": "DOCUMENT_UPLOAD_PENDING",
		"audit_pending": "AUDIT_PENDING",
		"docs_received": "AUDIT_PENDING",
		"correction_requested": "DOCUMENTS_REQUIRED",
		"in_preparation": "FORM_FILLING",
		"submitted": "SUBMITTED",
		"decision_received": "DELIVERED",
		"closed": "DELIVERED",
	}

	@classmethod
	def normalize_kanban_stage(cls, raw_stage: str) -> str:
		stage = (raw_stage or "").strip().upper().replace(" ", "_")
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
		if normalized in cls.KANBAN_STAGE_VALUES:
			return normalized
		return None

	@classmethod
	def to_kanban_stage(cls, backend_stage: str, app: Application | None = None) -> str:
		normalized = (backend_stage or "").strip().lower()

		# Explicitly dragged stages always win when present.
		if app:
			persisted = cls.normalize_persisted_kanban_stage(getattr(app, "kanban_stage", "") or "")
			if persisted:
				return persisted

			audit_result = (getattr(app, "audit_result", "") or "").strip().lower()
			full_payment_status = (getattr(app, "full_payment_status", "") or "").strip().lower()
			audit_fee_paid = bool(getattr(app, "audit_fee_paid", False))
			payment_confirmed = bool(getattr(app, "payment_confirmed", False))
			has_documents = Document.objects.filter(application=app).exists()

			# PRIORITY 1 - DELIVERED
			if normalized in {"closed", "decision_received"}:
				return "DELIVERED"

			# PRIORITY 2 - SUBMITTED
			if normalized == "submitted":
				return "SUBMITTED"

			# PRIORITY 3 - DOCUMENTS REQUIRED
			if normalized == "correction_requested" or audit_result in {"amber", "red"}:
				return "DOCUMENTS_REQUIRED"

			# PRIORITY 4 - AUDIT PENDING
			if audit_fee_paid and normalized in {"audit_pending", "docs_received"} and audit_result == "pending" and not payment_confirmed:
				return "AUDIT_PENDING"

			# PRIORITY 5 - AUDIT COMPLETED
			if audit_fee_paid and audit_result == "green" and not payment_confirmed and full_payment_status != "paid":
				return "AUDIT_COMPLETED"

			# PRIORITY 6 - PAYMENT PENDING
			if audit_result == "green" and full_payment_status in {"pending", "created"} and not payment_confirmed:
				return "PAYMENT_PENDING"

			# PRIORITY 7 - DOCUMENT UPLOAD PENDING
			if payment_confirmed and not has_documents:
				return "DOCUMENT_UPLOAD_PENDING"

			# PRIORITY 8 - FORM FILLING
			if payment_confirmed and has_documents and normalized == "in_preparation":
				return "FORM_FILLING"

			# PRIORITY 11 - NEW LEAD fallback
			return "NEW_LEAD"

		return cls.BACKEND_TO_KANBAN_STAGE.get(normalized, cls.normalize_kanban_stage(backend_stage))

	@classmethod
	def resolve_kanban_stage_for_app(cls, app: Application) -> str:
		persisted = cls.normalize_persisted_kanban_stage(getattr(app, "kanban_stage", "") or "")
		if persisted:
			return persisted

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
			"passport_renewal": "passport_renewal",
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

		return None

	def get(self, request):
		if self._is_staff_request(request):
			queryset = Application.objects.select_related("service", "user").order_by("-created_at")
		else:
			core_user = get_or_create_core_user(request.user)
			queryset = Application.objects.filter(user=core_user).select_related("service", "user").order_by("-created_at")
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

		# Ensure a unique placeholder token so MySQL unique constraint never collides on empty string.
		app = serializer.save(
			user=core_user,
			reference_number=generate_reference_number(),
			magic_link_token=uuid4().hex,
		)
		return api_success(
			"Application created successfully.",
			ApplicationSerializer(app).data,
			http_status=status.HTTP_201_CREATED,
		)


class ApplicationCreateAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	def post(self, request):
		core_user = get_or_create_core_user(request.user)
		service = ApplicationListCreateAPIView._resolve_service_from_type(request.data.get("service_type"))
		if not service:
			return api_error(
				{"service_type": ["This field is required. Provide a valid service_type."]},
				error_code="VALIDATION_ERROR",
			)

		app = Application.objects.create(
			user=core_user,
			service=service,
			reference_number=generate_reference_number(),
			magic_link_token=uuid4().hex,
		)
		return api_success(
			"Application created successfully.",
			{
				"application_id": str(app.id),
				"status": "created",
				"reference_number": app.reference_number,
			},
			http_status=status.HTTP_201_CREATED,
		)


class ApplicationDetailAPIView(APIView):
	authentication_classes = [FlexibleApplicationJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated]

	def get_object(self, request, reference_number):
		if isinstance(getattr(request, "user", None), StaffUser):
			return Application.objects.filter(reference_number=reference_number).select_related("service", "user").first()
		core_user = get_or_create_core_user(request.user)
		return Application.objects.filter(reference_number=reference_number, user=core_user).select_related("service", "user").first()

	def get(self, request, reference_number):
		app = self.get_object(request, reference_number)
		if not app:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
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
		response_data["unified_status"] = _resolve_unified_status(app)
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

		if "stage" not in request.data:
			return api_error("stage is required.", error_code="VALIDATION_ERROR")

		requested_stage = ApplicationListCreateAPIView.normalize_kanban_stage(request.data.get("stage", ""))
		app.kanban_stage = requested_stage
		app.save(update_fields=["kanban_stage", "updated_at"])

		response_data = ApplicationSerializer(app).data
		response_data["stage"] = requested_stage
		return api_success("Application stage updated successfully.", response_data)

	def delete(self, request, reference_number):
		app = self.get_object(request, reference_number)
		if not app:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		app.delete()
		return api_success("Application deleted successfully.")


class ApplicationStatusAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	def get(self, request, reference_number):
		core_user = get_or_create_core_user(request.user)
		app = Application.objects.filter(reference_number=reference_number, user=core_user).first()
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
			return Application.objects.filter(id=application_id).select_related("service", "user").first()
		core_user = get_or_create_core_user(request.user)
		return Application.objects.filter(id=application_id, user=core_user).select_related("service", "user").first()

	def get(self, request, application_id):
		app = self._get_object(request, application_id)
		if not app:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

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
		response_data["unified_status"] = _resolve_unified_status(app)
		return api_success("Application fetched successfully.", response_data)

	def patch(self, request, application_id):
		if not isinstance(getattr(request, "user", None), StaffUser):
			return api_error("Access denied for your role", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

		app = Application.objects.filter(id=application_id).first()
		if not app:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		updated_fields = ["updated_at"]

		if "stage" in request.data:
			requested_stage = ApplicationListCreateAPIView.normalize_kanban_stage(request.data.get("stage", ""))
			if requested_stage == "AUDIT_PENDING" and app.current_stage == "correction_requested":
				all_reuploaded, _, missing_documents = _all_flagged_documents_reuploaded(app)
				if not all_reuploaded:
					return api_error(
						{
							"message": "Cannot move to Audit Pending. Some flagged documents are still missing re-uploads.",
							"missing_documents": missing_documents,
						},
						error_code="MISSING_REUPLOADS",
						http_status=status.HTTP_400_BAD_REQUEST,
					)
			app.kanban_stage = requested_stage
			updated_fields.append("kanban_stage")
			if requested_stage == "AUDIT_PENDING":
				app.current_stage = "audit_pending"
				app.application_status = "audit_pending"
				updated_fields.extend(["current_stage", "application_status"])
		else:
			requested_stage = ApplicationListCreateAPIView.resolve_kanban_stage_for_app(app)

		if "notes" in request.data:
			app.notes = str(request.data.get("notes", "")).strip()
			updated_fields.append("notes")

		if "current_stage" in request.data:
			requested_current_stage = str(request.data.get("current_stage", "")).strip().lower()
			valid_current_stages = {choice[0] for choice in Application.STAGE_CHOICES}
			if requested_current_stage and requested_current_stage in valid_current_stages:
				app.current_stage = requested_current_stage
				updated_fields.append("current_stage")

		if "submission_date" in request.data:
			submission_date_raw = str(request.data.get("submission_date", "")).strip()
			if submission_date_raw:
				try:
					app.submission_date = datetime.fromisoformat(submission_date_raw)
				except ValueError:
					return api_error("submission_date must be ISO datetime format.", error_code="VALIDATION_ERROR")
			else:
				app.submission_date = None
			updated_fields.append("submission_date")

		if "approval_date" in request.data:
			approval_date_raw = str(request.data.get("approval_date", "")).strip()
			if approval_date_raw:
				try:
					app.approval_date = datetime.fromisoformat(approval_date_raw)
				except ValueError:
					return api_error("approval_date must be ISO datetime format.", error_code="VALIDATION_ERROR")
			else:
				app.approval_date = None
			updated_fields.append("approval_date")

		if "completion_date" in request.data:
			completion_date_raw = str(request.data.get("completion_date", "")).strip()
			if completion_date_raw:
				try:
					app.completion_date = datetime.fromisoformat(completion_date_raw)
				except ValueError:
					return api_error("completion_date must be ISO datetime format.", error_code="VALIDATION_ERROR")
			else:
				app.completion_date = None
			updated_fields.append("completion_date")

		if len(updated_fields) == 1:
			return api_error("At least one updatable field is required.", error_code="VALIDATION_ERROR")

		app.save(update_fields=list(dict.fromkeys(updated_fields)))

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

		notes = str(request.data.get("notes", "")).strip()
		application.notes = notes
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


class AdminDocumentStatusAPIView(APIView):
	authentication_classes = [StaffJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated]

	def patch(self, request, document_id):
		if not isinstance(request.user, StaffUser) and not getattr(request.user, "is_staff", False):
			return api_error("Access denied for your role", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

		document = Document.objects.select_related("application").filter(id=document_id).first()
		if not document:
			return api_error("Document not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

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


class ApplicationDocumentsAPIView(APIView):
	authentication_classes = [FlexibleApplicationJWTAuthentication]
	permission_classes = [permissions.IsAuthenticated]

	def get_application(self, request, reference_number):
		if isinstance(request.user, StaffUser):
			return Application.objects.filter(reference_number=reference_number).first()

		core_user = get_or_create_core_user(request.user)
		return Application.objects.filter(reference_number=reference_number, user=core_user).first()

	def get(self, request, reference_number):
		app = self.get_application(request, reference_number)
		if not app:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		docs = Document.objects.filter(application=app).order_by("-created_at")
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
		app = Application.objects.filter(reference_number=reference_number, user=core_user).select_related("service").first()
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

		_notify_staff_docs_reuploaded(app)

		response_data = ApplicationSerializer(app).data
		response_data["stage"] = ApplicationListCreateAPIView.resolve_kanban_stage_for_app(app)
		response_data["latest_audit_findings"] = _latest_audit_findings_payload(app)
		response_data["flagged_documents"] = _normalize_flagged_documents(app)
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

		full_path = _resolve_document_full_path(document.file_path)
		if not full_path or not full_path.exists() or not full_path.is_file():
			return api_error("Document file not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		try:
			file_bytes = full_path.read_bytes()
			if document.is_encrypted:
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

		app = Application.objects.filter(reference_number=reference_number, user=core_user).first()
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
		audit = AuditReport.objects.filter(id=audit_id, application__user=core_user).first()
		if not audit:
			return api_error("Audit not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		return api_success("Audit fetched successfully.", AuditReportSerializer(audit).data)


class AuditFindingsAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	def get(self, request, audit_id):
		core_user = get_or_create_core_user(request.user)
		audit = AuditReport.objects.filter(id=audit_id, application__user=core_user).first()
		if not audit:
			return api_error("Audit not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		findings = audit.findings.all().order_by("-created_at")
		return api_success("Audit findings fetched successfully.", AuditFindingSerializer(findings, many=True).data)


class DocumentAuditStartAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	def post(self, request):
		core_user = get_or_create_core_user(request.user)
		application_id = request.data.get("application_id")
		if not application_id:
			return api_error("application_id is required.", error_code="VALIDATION_ERROR")

		application = Application.objects.select_related("service").filter(id=application_id).first()

		if not application:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		if application.user_id != core_user.id:
			return api_error("You do not have access to this application.", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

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

		application = Application.objects.filter(reference_number=reference_number, user=core_user).first()
		if not application:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		if application.current_stage == "correction_requested" and application.audit_result == "red":
			return api_error("This case is rejected. Please contact support to proceed.", error_code="CASE_REJECTED")

		document_type = _resolve_audit_upload_document_type(application, str(requested_document_type), str(checklist_item_id))

		document = _save_audit_document(application, uploaded_file, document_type, document_name)
		if application.current_stage == "correction_requested" and application.audit_result == "amber":
			application.last_reuploaded_at = timezone.now()
			application.application_status = "reuploaded_pending_review"
			_append_audit_log(
				application,
				action="correction_document_uploaded",
				actor=f"customer:{core_user.email or core_user.id}",
				metadata={"document_type": document.document_type, "document_id": document.id},
			)
			application.save(update_fields=["last_reuploaded_at", "application_status", "audit_logs", "updated_at"])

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
		audit_report = AuditReport.objects.filter(id=audit_id, application__user=core_user).select_related("application", "application__service").first()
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
		application = Application.objects.filter(reference_number=reference_number, user=core_user).select_related("service").first()
		if not application:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		if application.audit_fee_paid:
			return api_error("Audit fee has already been paid.", error_code="ALREADY_PAID")

		application = _apply_audit_snapshot(application)
		audit_report = _get_audit_report(application)
		currency = _audit_currency()
		amount_minor = application.audit_fee_pence

		if application.audit_payment_order_id and application.audit_payment_status == "created":
			order_data = {
				"id": application.audit_payment_order_id,
				"amount": amount_minor,
				"currency": currency,
				"receipt": f"audit-{reference_number}",
			}
		else:
			try:
				order_data = create_razorpay_order(
					amount_minor=amount_minor,
					currency=currency,
					receipt=f"audit-{reference_number}",
					notes={
						"reference_number": reference_number,
						"purpose": "document_audit",
					},
				)
			except ValueError as exc:
				return api_error(str(exc), error_code="PAYMENT_PROVIDER_ERROR", http_status=status.HTTP_502_BAD_GATEWAY)

			application.audit_payment_order_id = order_data["id"]
			application.audit_payment_status = "created"
			application.save(update_fields=["audit_payment_order_id", "audit_payment_status", "updated_at"])

		response_data = {
			"order": order_data,
			"key_id": settings.RAZORPAY_KEY_ID,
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
		application = Application.objects.filter(reference_number=validated_data["reference_number"], user=core_user).select_related("service").first()
		if not application:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		if application.audit_fee_paid and application.audit_payment_id == validated_data["razorpay_payment_id"]:
			audit_report = _get_audit_report(application)
			payload = DocumentAuditSerializer(audit_report).data
			payload["checklist_items"] = _build_audit_checklist(application, audit_report)
			return api_success("Audit payment already verified.", payload)

		if application.audit_payment_order_id and application.audit_payment_order_id != validated_data["razorpay_order_id"]:
			return api_error("Payment order does not match this application.", error_code="PAYMENT_MISMATCH", http_status=status.HTTP_400_BAD_REQUEST)

		if not verify_razorpay_signature(
			validated_data["razorpay_order_id"],
			validated_data["razorpay_payment_id"],
			validated_data["razorpay_signature"],
		):
			return api_error("Invalid payment signature.", error_code="INVALID_SIGNATURE", http_status=status.HTTP_400_BAD_REQUEST)

		application = _apply_audit_snapshot(application)
		application.audit_fee_paid = True
		application.audit_fee_paid_at = timezone.now()
		application.audit_payment_id = validated_data["razorpay_payment_id"]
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
		application = Application.objects.filter(reference_number=reference_number, user=core_user).select_related("service").first()
		if not application:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		if application.payment_confirmed or application.full_payment_status == "paid":
			return api_error("Full payment is already completed for this application.", error_code="ALREADY_PAID")
		if application.audit_fee_paid:
			return api_error("Audit is already paid for this application.", error_code="AUDIT_ALREADY_PAID")

		application = _apply_audit_snapshot(application)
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

		if audit_result and audit_result not in {"green", "amber", "red"}:
			return api_error("audit_result must be green, amber, or red.", error_code="VALIDATION_ERROR")
		if overall_status and overall_status not in {"pass", "needs_correction", "incomplete"}:
			return api_error("overall_status must be pass, needs_correction, or incomplete.", error_code="VALIDATION_ERROR")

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
		application.flagged_documents = normalized_flagged_documents
		if application.audit_result == "green":
			application.current_stage = "docs_received"
			application.application_status = "approved"
			application.correction_requested_at = None
			application.kanban_stage = None
		else:
			application.current_stage = "correction_requested"
			application.application_status = "rejected" if application.audit_result == "red" else "correction_requested"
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

		audit_report.audit_status = "completed"
		audit_report.overall_status = overall_status or {
			"green": "pass",
			"amber": "needs_correction",
			"red": "incomplete",
		}.get(application.audit_result, "incomplete")
		audit_report.audit_date = timezone.now()
		audit_report.auditor_notes = auditor_notes
		audit_report.audit_fee = to_major_units(application.audit_fee_pence or _audit_fee_pence(), _audit_currency())
		audit_report.save(
			update_fields=["audit_status", "overall_status", "audit_date", "auditor_notes", "audit_fee", "updated_at"]
		)

		AuditFinding.objects.filter(audit_report=audit_report).delete()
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

		if application.audit_result == "green":
			customer_name = (f"{getattr(application.user, 'first_name', '')} {getattr(application.user, 'last_name', '')}".strip() or "Customer")
			amount_due_major = to_major_units(application.amount_due_pence or 0, _audit_currency())
			dashboard_url = f"{getattr(settings, 'FRONTEND_BASE_URL', 'http://localhost:3000').rstrip('/')}/dashboard"
			_send_application_email(
				application,
				subject="FlyOCI - Your Documents Are Approved",
				message=(
					f"Hi {customer_name},\n\n"
					f"Reference number: {application.reference_number}\n"
					"Your documents have been verified.\n"
					f"Please log in and complete your payment of GBP {amount_due_major} to proceed.\n"
					f"Pay now: {dashboard_url}\n"
					f"Audit credit applied: GBP {to_major_units(application.audit_credit_pence or 0, _audit_currency())}"
				),
				html_message=(
					f"<p>Hi {customer_name},</p>"
					f"<p>Reference number: <strong>{application.reference_number}</strong></p>"
					"<p>Your documents have been verified.</p>"
					f"<p>Please complete your payment of <strong>GBP {amount_due_major}</strong> to proceed.</p>"
					f"<p><a href=\"{dashboard_url}\">Pay Now</a></p>"
					f"<p>Audit credit applied: GBP {to_major_units(application.audit_credit_pence or 0, _audit_currency())}</p>"
				),
			)
		elif application.audit_result == "amber":
			customer_name = (f"{getattr(application.user, 'first_name', '')} {getattr(application.user, 'last_name', '')}".strip() or "Customer")
			dashboard_url = f"{getattr(settings, 'FRONTEND_BASE_URL', 'http://localhost:3000').rstrip('/')}/dashboard"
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
				subject="FlyOCI - Documents Need Correction",
				message=(
					f"Hi {customer_name},\n\n"
					f"Reference number: {application.reference_number}\n"
					"Please re-upload the following documents:\n"
					f"{findings_text}\n\n"
					"Log in to your dashboard to re-upload.\n"
					f"Dashboard: {dashboard_url}\n"
					"Deadline: please upload within 72 hours."
				),
				html_message=(
					f"<p>Hi {customer_name},</p>"
					f"<p>Reference number: <strong>{application.reference_number}</strong></p>"
					"<p>Please re-upload the following documents:</p>"
					f"<pre style=\"white-space:pre-wrap\">{findings_text}</pre>"
					f"<p><a href=\"{dashboard_url}\">Log In to Re-upload</a></p>"
					"<p>Deadline: please upload within 72 hours.</p>"
				),
			)
		elif application.audit_result == "red":
			customer_name = (f"{getattr(application.user, 'first_name', '')} {getattr(application.user, 'last_name', '')}".strip() or "Customer")
			reason = auditor_notes or "Please contact support for details."
			_send_application_email(
				application,
				subject="FlyOCI - Application Update",
				message=(
					f"Hi {customer_name},\n\n"
					f"Reference number: {application.reference_number}\n"
					"Your application cannot proceed.\n"
					f"Reason: {reason}\n"
					"Please contact support@flyoci.com"
				),
				html_message=(
					f"<p>Hi {customer_name},</p>"
					f"<p>Reference number: <strong>{application.reference_number}</strong></p>"
					"<p>Your application cannot proceed.</p>"
					f"<p>Reason: {reason}</p>"
					"<p>Please contact <a href=\"mailto:support@flyoci.com\">support@flyoci.com</a>.</p>"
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
		application = Application.objects.filter(reference_number=validated_data["reference_number"], user=core_user).select_related("service").first()
		if not application:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
		audit_skipped_with_disclaimer = bool(application.audit_skipped and application.audit_skip_disclaimer_accepted)
		if not application.audit_fee_paid and not audit_skipped_with_disclaimer:
			return api_error("Audit fee must be paid before full payment, or skip audit with disclaimer.", error_code="AUDIT_PAYMENT_REQUIRED")
		if application.audit_fee_paid and application.audit_result != "green":
			return api_error("Full payment is only available after a green audit result.", error_code="AUDIT_NOT_APPROVED")

		application = _apply_audit_snapshot(application)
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
			try:
				order_data = create_razorpay_order(
					amount_minor=application.amount_due_pence,
					currency=currency,
					receipt=f"full-{validated_data['reference_number']}",
					notes={
						"reference_number": validated_data["reference_number"],
						"purpose": "full_service_payment",
						"audit_credit_pence": str(application.audit_credit_pence),
					},
				)
			except ValueError as exc:
				return api_error(str(exc), error_code="PAYMENT_PROVIDER_ERROR", http_status=status.HTTP_502_BAD_GATEWAY)

			application.full_payment_order_id = order_data["id"]
			application.full_payment_status = "created"
			application.save(update_fields=["full_payment_order_id", "full_payment_status", "updated_at"])

		response_data = {
			"order": order_data,
			"key_id": settings.RAZORPAY_KEY_ID,
			"currency": currency,
			"amount_pence": application.amount_due_pence,
			"amount_major": str(to_major_units(application.amount_due_pence, currency)),
			"audit_credit_pence": application.audit_credit_pence,
			"service_total_pence": application.service_total_pence,
			"reference_number": validated_data["reference_number"],
		}
		return api_success("Full payment order created successfully.", response_data, http_status=status.HTTP_201_CREATED)


class FullPaymentVerifyAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	@transaction.atomic
	def post(self, request):
		core_user = get_or_create_core_user(request.user)
		serializer = FullPaymentSerializer(data=request.data)
		if not serializer.is_valid():
			return api_error(serializer.errors, error_code="VALIDATION_ERROR")

		validated_data = serializer.validated_data
		application = Application.objects.filter(reference_number=validated_data["reference_number"], user=core_user).select_related("service").first()
		if not application:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		if application.payment_confirmed and application.full_payment_id == validated_data["razorpay_payment_id"]:
			return api_success("Full payment already verified.", ApplicationSerializer(application).data)

		if application.full_payment_order_id and application.full_payment_order_id != validated_data["razorpay_order_id"]:
			return api_error("Payment order does not match this application.", error_code="PAYMENT_MISMATCH", http_status=status.HTTP_400_BAD_REQUEST)

		if not verify_razorpay_signature(
			validated_data["razorpay_order_id"],
			validated_data["razorpay_payment_id"],
			validated_data["razorpay_signature"],
		):
			return api_error("Invalid payment signature.", error_code="INVALID_SIGNATURE", http_status=status.HTTP_400_BAD_REQUEST)

		application = _apply_audit_snapshot(application)
		application.full_payment_id = validated_data["razorpay_payment_id"]
		application.full_payment_status = "paid"
		application.payment_confirmed = True
		application.payment_confirmed_at = timezone.now()
		application.current_stage = "paid"
		application.application_status = "paid"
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
				"amount_due_pence",
				"audit_logs",
				"updated_at",
			]
		)

		return api_success("Full payment verified successfully.", ApplicationSerializer(application).data)


class PaymentCheckoutAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	@transaction.atomic
	def post(self, request):
		core_user = get_or_create_core_user(request.user)
		reference_number = request.data.get("reference_number")
		if not reference_number:
			return api_error("reference_number is required.", error_code="VALIDATION_ERROR")

		app = Application.objects.filter(reference_number=reference_number, user=core_user).first()
		if not app:
			return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

		service_fee = Decimal(str(request.data.get("service_fee", "0")))
		government_fee = Decimal(str(request.data.get("government_fee", "0")))
		audit_credit = Decimal(str(request.data.get("audit_credit", "0")))
		discount_amount = Decimal(str(request.data.get("discount_amount", "0")))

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
		orders = Order.objects.filter(application__user=core_user).order_by("-created_at")
		return api_success("Orders fetched successfully.", OrderSerializer(orders, many=True).data)


class OrderDetailAPIView(APIView):
	permission_classes = [permissions.IsAuthenticated]

	def get(self, request, order_id):
		core_user = get_or_create_core_user(request.user)
		order = Order.objects.filter(id=order_id, application__user=core_user).first()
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


class PublicFaqAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def get(self, request):
		faq_data = [
			{
				"question": "Are you a government website?",
				"answer": "No, FlyOCI is an independent private service provider.",
			},
			{
				"question": "Why is there a GBP 15 document audit fee?",
				"answer": "The audit checks file quality and is adjusted against full service fees within 30 days.",
			},
		]
		return api_success("FAQs fetched successfully.", faq_data)


class PublicPricingAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def get(self, request):
		services = Service.objects.filter(is_active=True).order_by("service_name")
		return api_success("Pricing fetched successfully.", ServiceSerializer(services, many=True).data)


class TrackApplicationAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def get(self, request, reference_number):
		req_otp = request.query_params.get("otp", "").strip()
		app = Application.objects.filter(reference_number=reference_number).select_related("service", "user").first()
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

		return api_success(
			"Tracking data fetched successfully.",
			{
				"reference_number": app.reference_number,
				"file_number": app.file_number,
				"applicant_name": f"{app.user.first_name} {app.user.last_name}".strip() if app.user else "",
				"service": app.service.service_name,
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
					"payment_url": f"/indian-e-visa/payment?case={app.file_number}",
					"support_email": "support@flyoci.com",
					"support_whatsapp": "+447000000000",
				},
				"updated_at": app.updated_at,
			},
		)


class TrackDocumentsAPIView(APIView):
	permission_classes = [permissions.AllowAny]

	def get(self, request, reference_number):
		req_otp = request.query_params.get("otp", "").strip()
		app = Application.objects.filter(reference_number=reference_number).select_related("user").first()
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
		req_otp = request.query_params.get("otp", "").strip()
		app = Application.objects.filter(reference_number=reference_number).select_related("user").first()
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
