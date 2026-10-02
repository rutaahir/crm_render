import base64
import hashlib
import json
import re
import secrets
from html import escape
from datetime import datetime, timedelta
from decimal import Decimal
from email.utils import formataddr, parseaddr
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.conf import settings
from django.contrib.auth.models import User as AuthUser
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Q
from django.db.models import Max
from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken

from core.models import Application, Document, DocumentRequirement, Order, OriginCountryVisaOption, Payment, Service, Task, User

from core.stripe_helper import build_stripe_return_urls, create_stripe_checkout_session, verify_stripe_checkout_session


ALLOWED_VISA_DURATIONS = {"1-Year", "5-Year"}
ALLOWED_PURPOSES = {"Tourism", "Business", "Medical", "Conference", "Other"}
ORIGIN_OPTION_PLAN_PREFIX = "origin_opt_"
EXPRESS_OVERLAY_SUFFIX = "__express"
OTP_REGEX = re.compile(r"^\d{6}$")
OTP_EXPIRY_MINUTES = settings.OTP_EXPIRY_MINUTES
OTP_RESEND_COOLDOWN_MINUTES = settings.OTP_RESEND_COOLDOWN_MINUTES
MAX_EMAIL_OTP_RESENDS = settings.MAX_EMAIL_OTP_RESENDS


def apply_questionnaire_travel_answers(application, answers) -> None:
    """Copy optional e-Visa travel answers from the smart questionnaire onto the case."""
    if not isinstance(answers, dict) or not answers:
        return

    updates: list[str] = []

    raw_arrival = str(answers.get("intended_arrival_date") or "").strip()
    if raw_arrival:
        parsed = None
        for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
            try:
                parsed = datetime.strptime(raw_arrival[:10] if fmt == "%Y-%m-%d" else raw_arrival, fmt).date()
                break
            except ValueError:
                continue
        if parsed:
            application.intended_arrival_date = parsed
            updates.append("intended_arrival_date")

    port = str(answers.get("port_of_entry") or "").strip()
    if port:
        application.port_of_entry = port[:255]
        updates.append("port_of_entry")

    address = str(answers.get("address_in_india") or "").strip()
    if address:
        application.address_in_india = address
        updates.append("address_in_india")

    contact = str(answers.get("emergency_contact") or "").strip()
    if contact:
        application.emergency_contact = contact[:255]
        updates.append("emergency_contact")

    if updates:
        application.save(update_fields=[*updates, "updated_at"])


MAGIC_LINK_EXPIRY_MINUTES = 10
PENDING_TASK_STATUSES = ["new", "in_progress", "blocked"]


def otp_timing_data():
    return {
        "otp_expires_in_minutes": OTP_EXPIRY_MINUTES,
        "resend_cooldown_minutes": OTP_RESEND_COOLDOWN_MINUTES,
        "resend_cooldown_seconds": OTP_RESEND_COOLDOWN_MINUTES * 60,
        "max_resends": MAX_EMAIL_OTP_RESENDS,
    }


def _to_minor_units(amount: Decimal, currency: str) -> int:
    zero_decimal_currencies = {"JPY", "KRW", "VND"}
    if currency.upper() in zero_decimal_currencies:
        return int(amount.quantize(Decimal("1")))
    return int((amount * Decimal("100")).quantize(Decimal("1")))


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


def mask_email(email: str) -> str:
    if "@" not in email:
        return "***"
    name, domain = email.split("@", 1)
    if len(name) <= 2:
        return f"{name[0]}***@{domain}"
    return f"{name[0]}{'*' * (len(name) - 2)}{name[-1]}@{domain}"


def generate_case_number(case_prefix="EV"):
    year = timezone.now().strftime("%Y")
    start = f"FO-{case_prefix}-{year}-"
    latest = (
        Application.objects.filter(file_number__startswith=start)
        .aggregate(Max("id"))
        .get("id__max")
        or 0
    )
    return f"{start}{latest + 1:06d}"


def generate_magic_link_token():
    """Generate a secure token for passwordless login"""
    return secrets.token_urlsafe(32)


def tracking_case_id(app: Application) -> str:
    """Preferred public identifier for track URLs (file number, else reference)."""
    return ((app.file_number or "") or (app.reference_number or "")).strip()


def find_application_by_case_id(case_id: str, *, select_related: tuple[str, ...] = ("user",)):
    """Resolve an application by file_number or reference_number (any service)."""
    normalized = (case_id or "").strip()
    if not normalized:
        return None
    qs = Application.objects.filter(
        Q(file_number__iexact=normalized) | Q(reference_number__iexact=normalized)
    )
    if select_related:
        qs = qs.select_related(*select_related)
    return qs.first()


def find_evisa_application(
    case_id: str,
    *,
    email: str | None = None,
    select_related: tuple[str, ...] = ("user", "service"),
):
    """Resolve an e-Visa case by file_number or FO- reference (dashboard or dedicated flow)."""
    app = find_application_by_case_id(case_id, select_related=select_related)
    if not app:
        return None
    case_type = (app.case_type or "").strip().lower()
    service_type = (getattr(getattr(app, "service", None), "service_type", "") or "").strip().lower()
    if case_type != "evisa" and not service_type.startswith("evisa"):
        return None
    if email:
        owner = (getattr(getattr(app, "user", None), "email", "") or "").strip().lower()
        if owner != email.strip().lower():
            return None
    return _ensure_evisa_case_identity(app)


def _ensure_evisa_case_identity(app: Application) -> Application:
    """Backfill file_number / case_type for dashboard-created e-Visa applications."""
    updates: list[str] = []
    if not (app.file_number or "").strip() and (app.reference_number or "").strip():
        app.file_number = app.reference_number.strip()
        updates.append("file_number")
    if (app.case_type or "").strip().lower() != "evisa":
        service_type = (getattr(getattr(app, "service", None), "service_type", "") or "").strip().lower()
        if service_type.startswith("evisa"):
            app.case_type = "evisa"
            updates.append("case_type")
    if updates:
        updates.append("updated_at")
        app.save(update_fields=updates)
    return app


def generate_otp() -> str:
    """Generate a 6-digit numeric OTP."""
    return f"{secrets.randbelow(1000000):06d}"


def _frontend_base_url() -> str:
    from core.email_branding import get_frontend_base_url

    return get_frontend_base_url()


def _flyoci_logo_url(frontend_base_url: str) -> str:
    from core.email_branding import get_logo_url

    return get_logo_url()


def _render_email_shell(
    title: str,
    subtitle: str,
    body_html: str,
    cta_label: str = "",
    cta_url: str = "",
    secondary_cta_label: str = "",
    secondary_cta_url: str = "",
) -> str:
    safe_title = escape(title)
    safe_subtitle = escape(subtitle)
    safe_cta_label = escape(cta_label)
    safe_cta_url = escape(cta_url)
    safe_secondary_cta_label = escape(secondary_cta_label)
    safe_secondary_cta_url = escape(secondary_cta_url)
    logo_url = escape(_flyoci_logo_url(_frontend_base_url()))

    cta_html = ""
    if cta_label and cta_url:
        cta_html = (
            '<div style="margin-top:20px;margin-bottom:12px;">'
            f'<a href="{safe_cta_url}" '
            'style="display:inline-block;background:#1f4f8f;color:#ffffff;text-decoration:none;'
            'font-family:Arial,sans-serif;font-size:14px;font-weight:700;padding:10px 16px;border-radius:8px;">'
            f"{safe_cta_label}</a></div>"
        )
    if secondary_cta_label and secondary_cta_url:
        cta_html += (
            '<div style="margin-top:8px;margin-bottom:12px;">'
            f'<a href="{safe_secondary_cta_url}" '
            'style="display:inline-block;background:#ffffff;color:#1f4f8f;text-decoration:none;'
            'font-family:Arial,sans-serif;font-size:14px;font-weight:700;padding:10px 16px;border-radius:8px;border:1px solid #b9d5f5;">'
            f"{safe_secondary_cta_label}</a></div>"
        )

    return f"""
<div style="background:#f2f7fc;padding:24px 12px;">
    <div style="max-width:620px;margin:0 auto;background:#ffffff;border:1px solid #d5e3f5;border-radius:14px;overflow:hidden;">
        <div style="background:linear-gradient(135deg,#0f2a52 0%,#1f4f8f 100%);padding:18px 20px;">
            <img src="{logo_url}" alt="FlyOCI" style="height:34px;display:block;" />
        </div>
        <div style="padding:20px;">
            <p style="margin:0 0 8px 0;font-family:Arial,sans-serif;font-size:22px;line-height:1.3;font-weight:800;color:#0f2a52;">{safe_title}</p>
            <p style="margin:0 0 16px 0;font-family:Arial,sans-serif;font-size:13px;line-height:1.6;color:#5f7692;">{safe_subtitle}</p>
            {body_html}
            {cta_html}
            <p style="margin:18px 0 0 0;font-family:Arial,sans-serif;font-size:11px;line-height:1.6;color:#6f839d;">
                If you did not request this, you can safely ignore this email.
            </p>
        </div>
    </div>
</div>
"""


def send_magic_link_email(recipient_email: str, case_number: str, magic_link_token: str):
    """Send passwordless login link via email"""
    frontend_base_url = _frontend_base_url()

    magic_link_url = f"{frontend_base_url}/track?magic={magic_link_token}&case={case_number}"
    subject = f"FlyOCI Magic Login Link - {case_number}"
    message = f"""
Dear Applicant,

You requested a passwordless login link for your application: {case_number}

Magic link URL (tracking dashboard):
{magic_link_url}


This link remains valid until it expires.

If you didn't request this, ignore this email.

Best regards,
FlyOCI Team
"""

    body_html = f"""
      <p style=\"margin:0 0 12px 0;font-family:Arial,sans-serif;font-size:14px;line-height:1.6;color:#17345d;\">
                We received a request to open your tracking session for case <strong>{escape(case_number)}</strong>.
      </p>
      <p style=\"margin:0 0 8px 0;font-family:Arial,sans-serif;font-size:13px;color:#5f7692;\">
        This secure link is valid for <strong>{MAGIC_LINK_EXPIRY_MINUTES} minutes</strong>.
      </p>
            <p style=\"margin:0 0 4px 0;font-family:Arial,sans-serif;font-size:11px;color:#7f91a8;word-break:break-all;\">Magic link URL: {escape(magic_link_url)}</p>
    """
    html_message = _render_email_shell(
        "Secure Magic Link",
        "Open the secure link to track your application or continue where you left off.",
        body_html,
        cta_label="Open Tracking Link",
        cta_url=magic_link_url,
    )

    try:
        send_mail(subject, message, get_branded_from_email(), [recipient_email], html_message=html_message)
        return True
    except Exception as e:
        raise Exception(f"Magic link email failed: {str(e)}")



def get_aes256_key() -> bytes:
    configured = settings.DOCUMENT_AES256_KEY.strip()
    if configured:
        try:
            raw = base64.urlsafe_b64decode(configured)
            if len(raw) == 32:
                return raw
        except Exception:
            pass

    return hashlib.sha256(settings.SECRET_KEY.encode("utf-8")).digest()


def encrypt_bytes_aes256(data: bytes) -> bytes:
    key = get_aes256_key()
    nonce = secrets.token_bytes(12)
    aesgcm = AESGCM(key)
    encrypted = aesgcm.encrypt(nonce, data, None)
    return nonce + encrypted


def store_encrypted_file(file_obj, case_number: str, label: str):
    base_dir = Path(settings.MEDIA_ROOT) / "encrypted" / case_number
    base_dir.mkdir(parents=True, exist_ok=True)

    safe_name = file_obj.name.replace(" ", "_")
    out_name = f"{label}_{timezone.now().strftime('%Y%m%d%H%M%S')}_{safe_name}.enc"
    full_path = base_dir / out_name

    encrypted_content = encrypt_bytes_aes256(file_obj.read())
    with full_path.open("wb") as f:
        f.write(encrypted_content)

    rel_path = full_path.relative_to(settings.BASE_DIR)
    return str(rel_path).replace("\\", "/"), out_name


def get_or_create_customer(email, full_name, phone, nationality, country, registration_snapshot=None):
    first_name = ""
    last_name = ""
    if full_name.strip():
        parts = full_name.strip().split(" ", 1)
        first_name = parts[0]
        last_name = parts[1] if len(parts) > 1 else ""

    user, created = User.objects.get_or_create(
        email=email,
        defaults={
            "first_name": first_name,
            "last_name": last_name,
            "phone_number": phone,
            "nationality": nationality,
            "country": country,
            "role": "customer",
            "evisa_registration_snapshot": registration_snapshot or {},
        },
    )

    if not created:
        # Keep profile details in sync for resume/prefill flows.
        updates = []
        if first_name and user.first_name != first_name:
            user.first_name = first_name
            updates.append("first_name")
        if user.last_name != last_name:
            user.last_name = last_name
            updates.append("last_name")
        if phone and user.phone_number != phone:
            user.phone_number = phone
            updates.append("phone_number")
        if nationality and user.nationality != nationality:
            user.nationality = nationality
            updates.append("nationality")
        if country and user.country != country:
            user.country = country
            updates.append("country")
        if registration_snapshot:
            user.evisa_registration_snapshot = registration_snapshot
            updates.append("evisa_registration_snapshot")
        if updates:
            updates.append("updated_at")
            user.save(update_fields=updates)

    return user


def get_or_create_evisa_service(duration: str):
    is_five_year = "5" in (duration or "")
    service_type = "evisa_5year" if is_five_year else "evisa_1year"

    defaults = {
        "service_name": "e-Visa 5 Year" if is_five_year else "e-Visa 1 Year",
        "description": "Indian e-Visa assistance service",
        "base_fee": Decimal("80.00") if is_five_year else Decimal("56.00"),
        "government_fee": Decimal("70.00") if is_five_year else Decimal("32.00"),
        "total_fee": Decimal("150.00") if is_five_year else Decimal("88.00"),
        "service_type": service_type,
        "is_active": True,
    }

    service, _ = Service.objects.get_or_create(service_type=service_type, defaults=defaults)
    if not service.is_active:
        service.is_active = True
        service.save(update_fields=["is_active", "updated_at"])

    return service


def _parse_origin_option_id(raw) -> int | None:
    if raw in (None, "", "null"):
        return None
    try:
        option_id = int(raw)
    except (TypeError, ValueError):
        return None
    return option_id if option_id > 0 else None


def resolve_origin_visa_option(option_id: int | None) -> OriginCountryVisaOption | None:
    if not option_id:
        return None
    return (
        OriginCountryVisaOption.objects.filter(id=option_id, is_active=True)
        .select_related("service", "origin_country")
        .first()
    )


def origin_option_plan_code(option_id: int) -> str:
    return f"{ORIGIN_OPTION_PLAN_PREFIX}{int(option_id)}"


def strip_express_overlay(plan_code: str | None) -> str:
    code = (plan_code or "").strip()
    if code.endswith(EXPRESS_OVERLAY_SUFFIX):
        return code[: -len(EXPRESS_OVERLAY_SUFFIX)]
    return code


def with_express_overlay(plan_code: str | None) -> str:
    base = strip_express_overlay(plan_code)
    if not base:
        return "express"
    if base.lower() == "express":
        return base
    return f"{base}{EXPRESS_OVERLAY_SUFFIX}"


def plan_code_is_express(plan_code: str | None) -> bool:
    code = (plan_code or "").strip().lower()
    return (
        code == "express"
        or code.startswith("express")
        or code.endswith(EXPRESS_OVERLAY_SUFFIX)
        or "express" in code
        or code == "urgent"
        or code.startswith("urgent")
        or "urgent" in code
    )


def parse_origin_option_id_from_plan_code(plan_code: str | None) -> int | None:
    code = strip_express_overlay(plan_code)
    if not code.startswith(ORIGIN_OPTION_PLAN_PREFIX):
        return None
    return _parse_origin_option_id(code[len(ORIGIN_OPTION_PLAN_PREFIX) :])


def duration_for_evisa_service(service: Service | None, fallback: str = "1-Year") -> str:
    service_type = (getattr(service, "service_type", "") or "").strip().lower()
    if service_type == "evisa_5year":
        return "5-Year"
    if service_type.startswith("evisa"):
        return "1-Year"
    return fallback if fallback in ALLOWED_VISA_DURATIONS else "1-Year"


def resolve_evisa_checkout_amount(app: Application, requested_plan_code: str = ""):
    """Return (amount Decimal, plan_code str) for e-Visa Stripe checkout."""
    from core.country_pricing import get_active_country_offering, resolve_service_fee_major
    from core.fee_category_api import resolve_fee_plan

    plan_code = (requested_plan_code or app.fee_plan_code or "").strip()
    option_id = parse_origin_option_id_from_plan_code(plan_code)
    if option_id is None and getattr(app, "user", None):
        option_id = _parse_origin_option_id(
            (app.user.evisa_registration_snapshot or {}).get("origin_option_id")
        )
    option = resolve_origin_visa_option(option_id)
    if option is not None:
        code = origin_option_plan_code(option.id)
        if plan_code_is_express(plan_code):
            code = with_express_overlay(code)
        return option.fee, code

    pricing_country = (getattr(app, "pricing_country_slug", None) or "").strip()
    offering = get_active_country_offering(app.service, pricing_country)
    if offering is not None:
        amount, _source = resolve_service_fee_major(app.service, pricing_country)
        return amount, plan_code or "standard"

    plan = resolve_fee_plan(app.service, plan_code or None)
    if plan is not None:
        return plan.fee, plan.plan_code
    return app.service.total_fee, plan_code or "standard"


def send_otp_email(recipient_email: str, case_number: str, otp: str, purpose: str):
    subject = f"FlyOCI OTP for {purpose} - {case_number}"
    body = (
        f"Your OTP is: {otp}\n"
        f"Case Number: {case_number}\n"
        f"This OTP is valid for {OTP_EXPIRY_MINUTES} minutes.\n"
        "If you did not request this, please ignore this email."
    )

    body_html = f"""
      <p style=\"margin:0 0 10px 0;font-family:Arial,sans-serif;font-size:14px;line-height:1.6;color:#17345d;\">
        Use this One-Time Password to continue your request for case <strong>{escape(case_number)}</strong>.
      </p>
      <div style=\"margin:10px 0 12px 0;padding:12px 14px;border:1px dashed #b9d5f5;border-radius:10px;background:#f4f9ff;display:inline-block;\">
        <span style=\"font-family:'Courier New',monospace;font-size:28px;letter-spacing:6px;font-weight:800;color:#1f4f8f;\">{escape(otp)}</span>
      </div>
      <p style=\"margin:0;font-family:Arial,sans-serif;font-size:13px;color:#5f7692;\">
        OTP expires in <strong>{OTP_EXPIRY_MINUTES} minutes</strong>.
      </p>
    """
    html_message = _render_email_shell(
        "Verification OTP",
        f"Purpose: {purpose}",
        body_html,
    )

    send_mail(
        subject,
        body,
        get_branded_from_email(),
        [recipient_email],
        html_message=html_message,
        fail_silently=False,
    )


def get_branded_from_email() -> str:
    _, parsed_email = parseaddr(settings.DEFAULT_FROM_EMAIL or "")
    if not parsed_email:
        parsed_email = (settings.EMAIL_HOST_USER or "").strip()
    if not parsed_email:
        parsed_email = "no-reply@flyoci.local"
    return formataddr(("Fly OCI", parsed_email))


def _is_valid_email(value: str) -> bool:
    try:
        validate_email(value)
        return True
    except ValidationError:
        return False


def _is_valid_otp(value: str) -> bool:
    return bool(value and OTP_REGEX.match(value))


def _parse_purpose_from_notes(notes: str) -> str:
    if not notes:
        return ""
    marker = "Purpose:"
    if marker not in notes:
        return ""
    return notes.split(marker, 1)[1].strip().splitlines()[0].strip()


def _extract_registration_snapshot_from_notes(notes: str) -> dict:
    if not notes:
        return {}
    marker = "Registration Snapshot:"
    for line in notes.splitlines():
        if line.startswith(marker):
            raw = line[len(marker):].strip()
            if not raw:
                return {}
            try:
                payload = json.loads(raw)
                return payload if isinstance(payload, dict) else {}
            except Exception:
                return {}
    return {}


def _build_registration_notes_snapshot(
    *,
    full_name: str,
    mobile_number: str,
    nationality: str,
    country_of_residence: str,
    purpose_of_visit: str,
) -> str:
    snapshot = {
        "full_name": full_name,
        "mobile_number": mobile_number,
        "nationality": nationality,
        "country_of_residence": country_of_residence,
        "purpose_of_visit": purpose_of_visit,
    }
    return f"Purpose: {purpose_of_visit}\nRegistration Snapshot: {json.dumps(snapshot, ensure_ascii=True)}"


def _canonical_choice(value: str, allowed: list[str], fallback: str = "") -> str:
    normalized = (value or "").strip()
    if not normalized:
        return fallback
    by_key = {item.strip().lower(): item for item in allowed}
    if normalized.lower() in by_key:
        return by_key[normalized.lower()]
    return fallback


def _split_phone_number(phone_number: str) -> tuple[str, str]:
    raw = (phone_number or "").strip().replace(" ", "")
    if not raw:
        return "+44", ""

    known_codes = ["+971", "+91", "+65", "+61", "+44", "+1"]
    for code in known_codes:
        if raw.startswith(code):
            return code, raw[len(code):]

    if raw.startswith("+"):
        digits = "".join(ch for ch in raw[1:] if ch.isdigit())
        if len(digits) > 4:
            return f"+{digits[:3]}", digits[3:]

    return "+44", raw.lstrip("+")


def _resolve_resume_route(app: Application) -> tuple[str, str]:
    from urllib.parse import quote

    case_id = tracking_case_id(app)
    reference = (app.reference_number or case_id).strip()
    service_type = (getattr(getattr(app, "service", None), "service_type", "") or "").strip().lower()
    is_evisa = (app.case_type or "").strip().lower() == "evisa" or service_type.startswith("evisa")

    # OCI / apostille / passport / other → shared document-audit journey
    if not is_evisa:
        stage = (app.current_stage or "").strip().lower()
        if stage in {"submitted", "decision_received", "closed"}:
            return "track", f"/track?case={quote(case_id)}"
        return "resume", f"/dashboard/document-audit?reference={quote(reference)}&resume=1"

    # E-visa multi-step flow (email is confirmed at registration — no separate OTP page)
    if not app.payment_confirmed:
        return "payment", f"/indian-e-visa/payment?case={quote(case_id)}"

    if app.current_stage in {"paid", "correction_requested"}:
        return "upload_documents", f"/indian-e-visa/upload?case={quote(case_id)}"

    if app.current_stage in {"audit_pending", "docs_received", "in_preparation"}:
        return "review_submit", f"/indian-e-visa/review?case={quote(case_id)}"

    if app.current_stage in {"submitted", "decision_received", "closed"}:
        return "track", f"/track?case={quote(case_id)}"

    return "registration", f"/indian-e-visa?case={quote(case_id)}"



def _registration_prefill_data(app: Application) -> dict:
    user = app.user
    snapshot = _extract_registration_snapshot_from_notes(app.notes)
    minimal_prefill_only = not bool(snapshot)
    visa_duration = "5-Year" if app.service and app.service.service_type == "evisa_5year" else "1-Year"
    phone_source = str(snapshot.get("mobile_number") or "")
    country_code, phone = _split_phone_number(phone_source)
    full_name = f"{(user.first_name or '').strip()} {(user.last_name or '').strip()}".strip() or str(snapshot.get("full_name") or "")
    purpose = _parse_purpose_from_notes(app.notes) or str(snapshot.get("purpose_of_visit") or "")
    country_raw = str(snapshot.get("country_of_residence") or "")
    nationality_raw = str(snapshot.get("nationality") or "")
    if snapshot.get("visa_duration") in {"1-Year", "5-Year"}:
        visa_duration = str(snapshot.get("visa_duration"))

    if minimal_prefill_only:
        return {
            "visaDuration": visa_duration,
            "email": user.email if user else "",
            "confirmEmail": user.email if user else "",
            "countryCode": "+44",
            "phone": "",
            "fullName": full_name,
            "nationality": "",
            "countryOfResidence": "",
            "purposeOfVisit": "",
            "consent": False,
            "minimalPrefillOnly": True,
        }

    country_map = {
        "UK": "United Kingdom",
        "US": "United States",
        "OTHER": "Other",
    }
    country_of_residence = country_map.get(country_raw, country_raw)
    nationality = _canonical_choice(nationality_raw, ["British", "American", "Canadian", "Australian", "Indian", "Other"])
    country_of_residence = _canonical_choice(
        country_of_residence,
        ["United Kingdom", "United States", "Canada", "Australia", "UAE", "Singapore", "Other"],
    )
    purpose = _canonical_choice(purpose, ["Tourism", "Business", "Medical", "Conference", "Other"], fallback="Tourism")

    return {
        "visaDuration": visa_duration,
        "email": user.email if user else "",
        "confirmEmail": user.email if user else "",
        "countryCode": country_code,
        "phone": phone,
        "fullName": full_name,
        "nationality": nationality,
        "countryOfResidence": country_of_residence,
        "purposeOfVisit": purpose,
        "consent": bool(snapshot.get("consent", app.consent_captured)),
        "minimalPrefillOnly": False,
    }




def _normalize_phone(value: str) -> str:
    return re.sub(r"\D+", "", value or "")


def _normalize_bool(value):
    return str(value).strip().lower() in {"true", "1", "yes", "on"}


def _normalize_full_name(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip()).lower()


def _get_application_full_name(application: Application) -> str:
    snapshot = _extract_registration_snapshot_from_notes(application.notes)
    user_name = f"{(application.user.first_name or '').strip()} {(application.user.last_name or '').strip()}".strip()
    return user_name or str(snapshot.get("full_name") or "").strip()


def _has_active_evisa_application(email: str, full_name: str = ""):
    active_applications = (
        Application.objects.filter(user__email=email, case_type="evisa")
        .exclude(current_stage="closed")
        .exclude(application_status__in=["completed", "rejected"])
        .select_related("user")
    )

    normalized_full_name = _normalize_full_name(full_name)
    if not normalized_full_name:
        return active_applications.first()

    for active_app in active_applications:
        if _normalize_full_name(_get_application_full_name(active_app)) == normalized_full_name:
            return active_app

    return None


def _build_unique_username(base_value: str) -> str:
    base = re.sub(r"[^a-zA-Z0-9._-]+", "", (base_value or "").strip()) or "flyoci"
    candidate = base[:140]
    if not AuthUser.objects.filter(username=candidate).exists():
        return candidate

    for _ in range(20):
        suffix = secrets.token_hex(3)
        fallback = f"{base[:130]}-{suffix}"
        if not AuthUser.objects.filter(username=fallback).exists():
            return fallback

    return f"flyoci-{secrets.token_hex(6)}"


def _ensure_auth_user_for_core_user(core_user: User):
    auth_user = AuthUser.objects.filter(email=core_user.email).first()
    if auth_user:
        updates = []
        if not auth_user.first_name and core_user.first_name:
            auth_user.first_name = core_user.first_name
            updates.append("first_name")
        if not auth_user.last_name and core_user.last_name:
            auth_user.last_name = core_user.last_name
            updates.append("last_name")
        if updates:
            auth_user.save(update_fields=updates)
        return auth_user

    username_seed = core_user.email.split("@", 1)[0] if core_user.email else "flyoci"
    username = _build_unique_username(username_seed)

    return AuthUser.objects.create(
        username=username,
        email=core_user.email,
        first_name=core_user.first_name or "",
        last_name=core_user.last_name or "",
        is_active=True,
    )


class EVisaRegisterAPIView(APIView):
    permission_classes = [permissions.AllowAny]

    @transaction.atomic
    def post(self, request):
        required = [
            "email",
            "mobile_number",
            "full_name",
            "nationality",
            "country_of_residence",
            "purpose_of_visit",
            "visa_duration",
            "consent",
        ]
        missing = []
        for key in required:
            value = request.data.get(key)
            if value is None:
                missing.append(key)
                continue
            if isinstance(value, str) and not value.strip():
                missing.append(key)
        if missing:
            return api_error(f"Missing fields: {', '.join(missing)}", "VALIDATION_ERROR")

        email = request.data.get("email", "").strip()
        confirm_email = request.data.get("confirm_email", "").strip() or email
        mobile_number = request.data.get("mobile_number", "").strip()
        full_name = request.data.get("full_name", "").strip()
        nationality = request.data.get("nationality", "").strip()
        country_of_residence = request.data.get("country_of_residence", "").strip()
        purpose_of_visit = request.data.get("purpose_of_visit", "").strip()
        duration = request.data.get("visa_duration", "").strip()

        if not _is_valid_email(email):
            return api_error("Enter a valid email address.", "VALIDATION_ERROR")
        if len(full_name) < 2:
            return api_error("Full name must be at least 2 characters.", "VALIDATION_ERROR")
        if not re.match(r"^\+?[0-9]{7,15}$", mobile_number):
            return api_error("Enter a valid mobile number.", "VALIDATION_ERROR")
        if not nationality:
            return api_error("Nationality is required.", "VALIDATION_ERROR")
        if not country_of_residence:
            return api_error("Country of residence is required.", "VALIDATION_ERROR")
        if purpose_of_visit not in ALLOWED_PURPOSES:
            return api_error("Invalid purpose of visit.", "VALIDATION_ERROR")

        origin_option_id = _parse_origin_option_id(request.data.get("origin_option_id") or request.data.get("option"))
        origin_option = resolve_origin_visa_option(origin_option_id)
        if origin_option_id and origin_option is None:
            return api_error("Invalid origin visa option.", "VALIDATION_ERROR")

        if origin_option is not None:
            service = origin_option.service
            duration = duration_for_evisa_service(service, duration)
        else:
            if duration not in ALLOWED_VISA_DURATIONS:
                return api_error("Invalid visa duration.", "VALIDATION_ERROR")
            service = get_or_create_evisa_service(duration)

        if not _normalize_bool(request.data.get("consent")):
            return api_error("Consent is mandatory.", "VALIDATION_ERROR")

        active_app = _has_active_evisa_application(email, full_name)
        if active_app:
            return api_error(
                f"An active application already exists for {full_name} (case {active_app.file_number}).",
                "USER_ALREADY_EXISTS",
                status.HTTP_409_CONFLICT,
            )

        case_number = generate_case_number("EV")

        registration_snapshot = {
            "case_number": case_number,
            "email": email,
            "confirm_email": confirm_email,
            "mobile_number": mobile_number,
            "full_name": full_name,
            "nationality": nationality,
            "country_of_residence": country_of_residence,
            "purpose_of_visit": purpose_of_visit,
            "visa_duration": duration,
            "origin_option_id": origin_option.id if origin_option else None,
            "origin_slug": (origin_option.origin_country.slug if origin_option else "") or "",
            "consent": True,
            "consent_timestamp": timezone.now().isoformat(),
            "consent_ip": request.META.get("REMOTE_ADDR") or "",
        }

        customer = get_or_create_customer(
            email=email,
            full_name=full_name,
            phone=mobile_number,
            nationality=nationality,
            country=country_of_residence,
            registration_snapshot=registration_snapshot,
        )

        from core.currency_helper import to_minor_units

        fee_plan_code = ""
        fee_plan_fee_pence = None
        service_total_pence = 0
        if origin_option is not None:
            fee_plan_code = origin_option_plan_code(origin_option.id)
            fee_plan_fee_pence = to_minor_units(origin_option.fee, settings.AUDIT_CURRENCY)
            service_total_pence = fee_plan_fee_pence

        application = Application.objects.create(
            user=customer,
            service=service,
            case_type="evisa",
            file_number=case_number,
            reference_number=case_number,
            magic_link_token=generate_magic_link_token(),
            current_stage="email_confirmed",
            application_status="draft",
            consent_captured=True,
            consent_timestamp=timezone.now(),
            consent_ip=request.META.get("REMOTE_ADDR"),
            email_confirmed=True,
            email_confirmed_at=timezone.now(),
            email_otp="",
            email_otp_expires=None,
            fee_plan_code=fee_plan_code,
            fee_plan_fee_pence=fee_plan_fee_pence,
            service_total_pence=service_total_pence,
            notes=_build_registration_notes_snapshot(
                full_name=full_name,
                mobile_number=mobile_number,
                nationality=nationality,
                country_of_residence=country_of_residence,
                purpose_of_visit=purpose_of_visit,
            ),
        )

        auth_user = _ensure_auth_user_for_core_user(customer)
        refresh = RefreshToken.for_user(auth_user)

        return api_success(
            "Registration successful.",
            {
                "case_number": case_number,
                "masked_email": mask_email(email),
                "next_step": "payment",
                "payment_url": f"/indian-e-visa/payment?case={case_number}",
                "confirm_url": f"/indian-e-visa/payment?case={case_number}",
                "application_id": application.id,
                "user": {
                    "id": auth_user.id,
                    "username": auth_user.username,
                    "email": auth_user.email,
                    "first_name": auth_user.first_name,
                    "last_name": auth_user.last_name,
                },
                "tokens": {
                    "access": str(refresh.access_token),
                    "refresh": str(refresh),
                },
                **otp_timing_data(),
            },
            http_status=status.HTTP_201_CREATED,
        )


class EVisaRegistrationUpdateAPIView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    @transaction.atomic
    def post(self, request):
        required = [
            "case_number",
            "email",
            "mobile_number",
            "full_name",
            "nationality",
            "country_of_residence",
            "purpose_of_visit",
            "visa_duration",
            "consent",
        ]
        missing = []
        for key in required:
            value = request.data.get(key)
            if value is None:
                missing.append(key)
                continue
            if isinstance(value, str) and not value.strip():
                missing.append(key)
        if missing:
            return api_error(f"Missing fields: {', '.join(missing)}", "VALIDATION_ERROR")

        case_number = request.data.get("case_number", "").strip().upper()
        email = request.data.get("email", "").strip()
        confirm_email = request.data.get("confirm_email", "").strip() or email
        mobile_number = request.data.get("mobile_number", "").strip()
        full_name = request.data.get("full_name", "").strip()
        nationality = request.data.get("nationality", "").strip()
        country_of_residence = request.data.get("country_of_residence", "").strip()
        purpose_of_visit = request.data.get("purpose_of_visit", "").strip()
        duration = request.data.get("visa_duration", "").strip()

        if not case_number:
            return api_error("case_number is required.", "VALIDATION_ERROR")
        if not _is_valid_email(email):
            return api_error("Enter a valid email address.", "VALIDATION_ERROR")
        if email != request.user.email:
            return api_error("Email must match your logged-in account.", "UNAUTHORIZED", status.HTTP_403_FORBIDDEN)
        if len(full_name) < 2:
            return api_error("Full name must be at least 2 characters.", "VALIDATION_ERROR")
        if not re.match(r"^\+?[0-9]{7,15}$", mobile_number):
            return api_error("Enter a valid mobile number.", "VALIDATION_ERROR")
        if not nationality:
            return api_error("Nationality is required.", "VALIDATION_ERROR")
        if not country_of_residence:
            return api_error("Country of residence is required.", "VALIDATION_ERROR")
        if purpose_of_visit not in ALLOWED_PURPOSES:
            return api_error("Invalid purpose of visit.", "VALIDATION_ERROR")
        if duration not in ALLOWED_VISA_DURATIONS:
            return api_error("Invalid visa duration.", "VALIDATION_ERROR")
        if not _normalize_bool(request.data.get("consent")):
            return api_error("Consent is mandatory.", "VALIDATION_ERROR")

        service = get_or_create_evisa_service(duration)
        core_user = get_or_create_customer(
            email=email,
            full_name=full_name,
            phone=mobile_number,
            nationality=nationality,
            country=country_of_residence
        )

        app = (
            Application.objects.filter(
                file_number=case_number,
                case_type="evisa",
                user__email=request.user.email,
            )
            .select_related("user")
            .first()
        )
        if not app:
            app = Application.objects.create(
                user=core_user,
                service=service,
                case_type="evisa",
                file_number=case_number,
                reference_number=case_number,
                current_stage="registered",
                application_status="draft",
                consent_captured=False,
                notes="",
            )

        if app.current_stage in {"submitted", "decision_received", "closed"}:
            return api_error(
                "This case can no longer be edited at the current stage.",
                "CASE_LOCKED",
                status.HTTP_409_CONFLICT,
            )
        registration_snapshot = {
            "case_number": app.file_number,
            "email": email,
            "confirm_email": confirm_email,
            "mobile_number": mobile_number,
            "full_name": full_name,
            "nationality": nationality,
            "country_of_residence": country_of_residence,
            "purpose_of_visit": purpose_of_visit,
            "visa_duration": duration,
            "consent": True,
            "consent_timestamp": timezone.now().isoformat(),
            "consent_ip": request.META.get("REMOTE_ADDR") or "",
        }

        customer = app.user
        name_parts = full_name.split(" ", 1)
        first_name = name_parts[0]
        last_name = name_parts[1] if len(name_parts) > 1 else ""

        customer.first_name = first_name
        customer.last_name = last_name
        customer.phone_number = mobile_number
        customer.nationality = nationality
        customer.country = country_of_residence
        customer.evisa_registration_snapshot = registration_snapshot
        customer.save(
            update_fields=[
                "first_name",
                "last_name",
                "phone_number",
                "nationality",
                "country",
                "evisa_registration_snapshot",
                "updated_at",
            ]
        )

        auth_user = request.user
        auth_user.first_name = first_name
        auth_user.last_name = last_name
        auth_user.save(update_fields=["first_name", "last_name"])

        app.service = service
        app.notes = _build_registration_notes_snapshot(
            full_name=full_name,
            mobile_number=mobile_number,
            nationality=nationality,
            country_of_residence=country_of_residence,
            purpose_of_visit=purpose_of_visit,
        )
        app.consent_captured = True
        app.consent_timestamp = timezone.now()
        app.consent_ip = request.META.get("REMOTE_ADDR")
        app.save(
            update_fields=[
                "service",
                "notes",
                "consent_captured",
                "consent_timestamp",
                "consent_ip",
                "updated_at",
            ]
        )

        next_step, resume_url = _resolve_resume_route(app)

        return api_success(
            "Application details updated successfully.",
            {
                "case_number": app.file_number,
                "next_step": next_step,
                "resume_url": resume_url,
                "registration_prefill": _registration_prefill_data(app),
            },
        )


class EVisaConfigAPIView(APIView):
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        return api_success("e-Visa config fetched.", otp_timing_data())


class EVisaConfirmEmailVerifyAPIView(APIView):
    permission_classes = [permissions.AllowAny]

    @transaction.atomic
    def post(self, request):
        case_number = request.data.get("case_number", "").strip()
        otp = request.data.get("otp", "").strip()

        if not case_number:
            return api_error("case_number is required.", "VALIDATION_ERROR")
        if not _is_valid_otp(otp):
            return api_error("A valid 6-digit OTP is required.", "VALIDATION_ERROR")

        app = find_evisa_application(case_number, select_related=("user",))
        if not app:
            return api_error("Case not found.", "NOT_FOUND", status.HTTP_404_NOT_FOUND)

        if app.email_confirmed:
            auth_user = _ensure_auth_user_for_core_user(app.user)
            refresh = RefreshToken.for_user(auth_user)
            return api_success(
                "Email already confirmed.",
                {
                    "case_number": app.file_number,
                    "user": {
                        "id": auth_user.id,
                        "username": auth_user.username,
                        "email": auth_user.email,
                        "first_name": auth_user.first_name,
                        "last_name": auth_user.last_name,
                    },
                    "tokens": {
                        "access": str(refresh.access_token),
                        "refresh": str(refresh),
                    },
                    "next_step": "payment",
                    "payment_url": f"/indian-e-visa/payment?case={app.file_number}",
                },
            )

        if app.email_otp != otp:
            return api_error("Invalid OTP.", "INVALID_OTP", status.HTTP_400_BAD_REQUEST)
        if not app.email_otp_expires or app.email_otp_expires < timezone.now():
            return api_error("OTP expired.", "OTP_EXPIRED", status.HTTP_400_BAD_REQUEST)

        app.email_confirmed = True
        app.email_confirmed_at = timezone.now()
        app.current_stage = "email_confirmed"
        app.save(update_fields=["email_confirmed", "email_confirmed_at", "current_stage", "updated_at"])

        auth_user = _ensure_auth_user_for_core_user(app.user)
        refresh = RefreshToken.for_user(auth_user)

        return api_success(
            "Email confirmed.",
            {
                "case_number": app.file_number,
                "user": {
                    "id": auth_user.id,
                    "username": auth_user.username,
                    "email": auth_user.email,
                    "first_name": auth_user.first_name,
                    "last_name": auth_user.last_name,
                },
                "tokens": {
                    "access": str(refresh.access_token),
                    "refresh": str(refresh),
                },
                "next_step": "payment",
                "payment_url": f"/indian-e-visa/payment?case={app.file_number}",
            },
        )


class EVisaResendEmailAPIView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        case_number = request.data.get("case_number", "").strip()
        if not case_number:
            return api_error("case_number is required.", "VALIDATION_ERROR")

        app = find_evisa_application(case_number, select_related=("user",))
        if not app:
            return api_error("Case not found.", "NOT_FOUND", status.HTTP_404_NOT_FOUND)
        if app.email_confirmed:
            return api_error("Email is already confirmed for this case.", "ALREADY_CONFIRMED", status.HTTP_400_BAD_REQUEST)

        # Check if already resent once (limit: 1 resend only)
        if app.email_otp_resend_count >= MAX_EMAIL_OTP_RESENDS:
            return api_error(
                f"OTP resend limit reached. Maximum {MAX_EMAIL_OTP_RESENDS} resend(s) allowed.",
                "RESEND_LIMIT_REACHED",
                status.HTTP_429_TOO_MANY_REQUESTS,
            )

        # Check resend cooldown timer
        if app.email_otp_last_resend_at:
            time_since_resend = timezone.now() - app.email_otp_last_resend_at
            cooldown = timedelta(minutes=OTP_RESEND_COOLDOWN_MINUTES)
            if time_since_resend < cooldown:
                remaining = int((cooldown - time_since_resend).total_seconds())
                return api_error(
                    f"Please wait {remaining} seconds before resending OTP.",
                    "COOLDOWN_ACTIVE",
                    status.HTTP_429_TOO_MANY_REQUESTS,
                )

        # Generate new OTP
        otp = generate_otp()
        app.email_otp = otp
        app.email_otp_expires = timezone.now() + timedelta(minutes=OTP_EXPIRY_MINUTES)
        app.email_otp_resend_count += 1
        app.email_otp_last_resend_at = timezone.now()
        app.save(update_fields=["email_otp", "email_otp_expires", "email_otp_resend_count", "email_otp_last_resend_at", "updated_at"])

        try:
            send_otp_email(app.user.email, app.file_number, otp, "Email Confirmation")
        except Exception as exc:
            if settings.DEBUG:
                return api_success(
                    "Confirmation email resend simulated (DEV mode: SMTP unavailable).",
                    {
                        "case_number": app.file_number,
                        "resends_remaining": max(0, MAX_EMAIL_OTP_RESENDS - app.email_otp_resend_count),
                        "next_resend_available_at": (app.email_otp_last_resend_at + timedelta(minutes=OTP_RESEND_COOLDOWN_MINUTES)).isoformat() if app.email_otp_last_resend_at else None,
                        **otp_timing_data(),
                    },
                )
            return api_error("Failed to resend OTP email. Check SMTP settings.", "SMTP_ERROR", status.HTTP_500_INTERNAL_SERVER_ERROR)

        return api_success(
            "Confirmation email resent.",
            {
                "case_number": app.file_number,
                "resends_remaining": max(0, MAX_EMAIL_OTP_RESENDS - app.email_otp_resend_count),
                "next_resend_available_at": (app.email_otp_last_resend_at + timedelta(minutes=OTP_RESEND_COOLDOWN_MINUTES)).isoformat() if app.email_otp_last_resend_at else None,
                **otp_timing_data(),
            },
        )


class EVisaPaymentConfirmAPIView(APIView):
    permission_classes = [permissions.AllowAny]

    @transaction.atomic
    def post(self, request):
        case_number = request.data.get("case_number", "").strip()
        payment_reference = request.data.get("payment_reference", "").strip()
        stripe_session_id = str(request.data.get("stripe_session_id") or "").strip()
        payment_intent_id = str(request.data.get("payment_intent_id") or "").strip()
        razorpay_order_id = request.data.get("razorpay_order_id", "").strip()
        razorpay_payment_id = request.data.get("razorpay_payment_id", "").strip()
        razorpay_signature = request.data.get("razorpay_signature", "").strip()

        if not case_number:
            return api_error("case_number is required.", "VALIDATION_ERROR")

        app = find_evisa_application(case_number, select_related=("service",))
        if not app:
            return api_error("Case not found.", "NOT_FOUND", status.HTTP_404_NOT_FOUND)
        if not app.email_confirmed:
            app.email_confirmed = True
            app.email_confirmed_at = timezone.now()
            if not app.current_stage or app.current_stage == "registered":
                app.current_stage = "email_confirmed"
            app.save(update_fields=["email_confirmed", "email_confirmed_at", "current_stage", "updated_at"])
        if app.payment_confirmed:
            return api_success(
                "Payment already confirmed.",
                {
                    "case_number": app.file_number,
                    "next_step": "upload_documents",
                    "upload_url": f"/indian-e-visa/upload?case={app.file_number}",
                },
            )

        order = None
        transaction_id = ""
        payment_gateway = "manual"
        payment_method = "bank_transfer"
        gateway_payload = {}

        if razorpay_order_id or razorpay_payment_id or razorpay_signature:
            return api_error(
                "Online card payments now use Stripe. Submit stripe_session_id after checkout instead of Razorpay fields.",
                "VALIDATION_ERROR",
            )

        session_id = stripe_session_id or payment_intent_id
        if session_id:
            try:
                payment_data = verify_stripe_checkout_session(
                    session_id,
                    expected_reference=app.file_number,
                    expected_purpose="evisa_payment",
                )
            except ValueError:
                return api_error("Invalid payment session.", "INVALID_SIGNATURE", status.HTTP_400_BAD_REQUEST)

            order = Order.objects.filter(order_number=session_id, application=app).first()
            if not order:
                return api_error("Payment order not found for this case.", "ORDER_NOT_FOUND", status.HTTP_404_NOT_FOUND)

            order.order_status = "paid"
            order.save(update_fields=["order_status", "updated_at"])
            transaction_id = payment_data["payment_id"]
            payment_gateway = "stripe"
            payment_method = "credit_card"
            gateway_payload = {
                "gateway": "stripe",
                "stripe_session_id": session_id,
                "payment_intent_id": payment_data["payment_id"],
            }
        else:
            if not payment_reference:
                return api_error("payment_reference is required.", "VALIDATION_ERROR")
            if len(payment_reference) < 4:
                return api_error("payment_reference is invalid.", "VALIDATION_ERROR")

            amount = app.service.total_fee
            order = Order.objects.create(
                application=app,
                order_number=f"PAY-{timezone.now().strftime('%Y%m')}-{secrets.randbelow(1000000):06d}",
                service_fee=app.service.base_fee,
                government_fee=app.service.government_fee,
                total_amount=amount,
                final_amount=amount,
                order_status="paid",
            )
            transaction_id = payment_reference
            gateway_payload = {
                "gateway": "manual",
                "payment_reference": payment_reference,
            }

        Payment.objects.update_or_create(
            order=order,
            transaction_id=transaction_id or None,
            defaults={
                "payment_method": payment_method,
                "amount": order.final_amount,
                "payment_status": "completed",
                "payment_date": timezone.now(),
                "gateway_response": json.dumps(gateway_payload, ensure_ascii=True),
                "receipt_number": order.order_number,
            },
        )

        app.payment_confirmed = True
        app.payment_confirmed_at = timezone.now()
        app.current_stage = "paid"
        app.application_status = "under_review"
        app.kanban_stage = "DOCUMENT_UPLOAD_PENDING"
        app.save(
            update_fields=[
                "payment_confirmed",
                "payment_confirmed_at",
                "current_stage",
                "application_status",
                "kanban_stage",
                "updated_at",
            ]
        )
        # Do not create form_filling yet — e-Visa still needs document upload + review.
        # Document upload creates document_review; completing that creates form_filling.

        return api_success(
            "Payment confirmed.",
            {
                "case_number": app.file_number,
                "order_id": order.id,
                "payment_reference": transaction_id,
                "payment_gateway": payment_gateway,
                "next_step": "upload_documents",
                "upload_url": f"/indian-e-visa/upload?case={app.file_number}",
            },
            http_status=status.HTTP_201_CREATED,
        )


class EVisaPaymentCreateOrderAPIView(APIView):
    permission_classes = [permissions.AllowAny]

    @transaction.atomic
    def post(self, request):
        case_number = request.data.get("case_number", "").strip()

        if not case_number:
            return api_error("case_number is required.", "VALIDATION_ERROR")

        app = find_evisa_application(case_number, select_related=("service", "user"))
        if not app:
            return api_error("Case not found.", "NOT_FOUND", status.HTTP_404_NOT_FOUND)
        if not app.email_confirmed:
            app.email_confirmed = True
            app.email_confirmed_at = timezone.now()
            if not app.current_stage or app.current_stage == "registered":
                app.current_stage = "email_confirmed"
            app.save(update_fields=["email_confirmed", "email_confirmed_at", "current_stage", "updated_at"])
        if app.payment_confirmed:
            return api_error("Payment already completed for this case.", "ALREADY_PAID", status.HTTP_400_BAD_REQUEST)

        amount, plan_code = resolve_evisa_checkout_amount(
            app,
            str(request.data.get("plan_code") or request.data.get("origin_option_id") or "").strip(),
        )
        # Allow passing bare option id as plan_code alternative.
        option_id = _parse_origin_option_id(request.data.get("origin_option_id") or request.data.get("option"))
        if option_id:
            option = resolve_origin_visa_option(option_id)
            if option is not None:
                amount, plan_code = option.fee, origin_option_plan_code(option.id)

        currency = settings.AUDIT_CURRENCY
        amount_minor = _to_minor_units(amount, currency)

        case_id = tracking_case_id(app)
        success_url, cancel_url = build_stripe_return_urls(
            "/indian-e-visa/payment",
            reference_number=case_id,
            extra_query={"payment_kind": "evisa", "case": case_id},
        )

        try:
            stripe_order = create_stripe_checkout_session(
                amount_minor=amount_minor,
                currency=currency,
                product_name="FlyOCI Indian e-Visa",
                metadata={
                    "reference_number": case_id,
                    "purpose": "evisa_payment",
                    "case_number": case_id,
                    "case_type": "evisa",
                    "fee_plan_code": plan_code,
                },
                success_url=success_url,
                cancel_url=cancel_url,
                customer_email=app.user.email or "",
            )
        except ValueError as exc:
            return api_error(str(exc), "PAYMENT_GATEWAY_ERROR", status.HTTP_502_BAD_GATEWAY)
        except Exception as exc:
            return api_error(str(exc), "PAYMENT_GATEWAY_ERROR", status.HTTP_502_BAD_GATEWAY)

        # Lock immutable snapshot on Application only when not yet set / unpaid.
        if not app.payment_confirmed:
            if not app.fee_plan_code:
                app.fee_plan_code = plan_code
            if app.fee_plan_fee_pence is None:
                app.fee_plan_fee_pence = amount_minor
            if not app.service_total_pence:
                app.service_total_pence = amount_minor
            app.save(update_fields=["fee_plan_code", "fee_plan_fee_pence", "service_total_pence", "updated_at"])

        order = Order.objects.create(
            application=app,
            order_number=stripe_order.get("id", f"STRIPE-{timezone.now().strftime('%Y%m%d%H%M%S')}-{secrets.randbelow(1000):03d}"),
            service_fee=app.service.base_fee,
            government_fee=app.service.government_fee,
            total_amount=amount,
            final_amount=amount,
            fee_plan_code=plan_code,
            order_status="pending",
        )

        return api_success(
            "Stripe checkout session created.",
            {
                "case_number": app.file_number,
                "stripe_session_id": stripe_order.get("id"),
                "checkout_url": stripe_order.get("url"),
                "publishable_key": settings.STRIPE_PUBLISHABLE_KEY,
                "key_id": settings.STRIPE_PUBLISHABLE_KEY,
                "amount": stripe_order.get("amount", amount_minor),
                "currency": stripe_order.get("currency", currency),
                "order_id": order.id,
                "name": "Fly OCI",
                "description": f"Indian e-Visa assistance - {app.file_number}",
                "prefill": {
                    "name": f"{app.user.first_name} {app.user.last_name}".strip(),
                    "email": app.user.email,
                    "contact": app.user.phone_number,
                },
            },
            http_status=status.HTTP_201_CREATED,
        )


def _map_requirement_code_to_document_type(code: str) -> str:
    """Map catalog requirement codes onto Document.DOCUMENT_TYPES choices."""
    key = (code or "").strip().lower().replace("-", "_")
    known = {choice[0] for choice in Document.DOCUMENT_TYPES}
    if key in known:
        return key

    aliases = {
        "passport_bio_page": "passport",
        "passport_biodata": "passport",
        "passport_photo_page": "passport",
        "passport": "passport",
        "applicant_photograph": "photograph",
        "applicant_photo": "photograph",
        "photograph": "photograph",
        "photo": "photograph",
        "proof_of_address": "proof_of_address",
        "old_oci": "old_oci",
        "birth_certificate": "birth_certificate",
        "marriage_certificate": "marriage_certificate",
        "divorce_decree": "divorce_decree",
        "signature": "signature",
        "affidavit": "affidavit",
        "apostille": "apostille",
    }
    if key in aliases:
        return aliases[key]
    if "passport" in key:
        return "passport"
    if "photo" in key:
        return "photograph"
    return "other"


_EXT_TO_MIME = {
    "pdf": {"application/pdf"},
    "jpg": {"image/jpeg"},
    "jpeg": {"image/jpeg"},
    "png": {"image/png"},
    "webp": {"image/webp"},
    "heic": {"image/heic", "image/heif"},
    "doc": {"application/msword"},
    "docx": {"application/vnd.openxmlformats-officedocument.wordprocessingml.document"},
}


def _normalize_requirement_file_types(raw) -> list[str]:
    if not isinstance(raw, (list, tuple)) or not raw:
        return ["pdf", "jpg", "png"]
    out: list[str] = []
    seen: set[str] = set()
    for value in raw:
        ext = str(value or "").strip().lower().lstrip(".")
        if ext == "jpeg":
            ext = "jpg"
        if not ext or ext in seen:
            continue
        seen.add(ext)
        out.append(ext)
    return out or ["pdf", "jpg", "png"]


def _validate_uploaded_file_against_requirement(file_obj, req: DocumentRequirement) -> tuple[bool, str | None]:
    allowed = _normalize_requirement_file_types(getattr(req, "allowed_file_types", None))
    name = getattr(file_obj, "name", "") or ""
    dot = name.rfind(".")
    ext = name[dot + 1 :].lower() if dot >= 0 else ""
    if ext == "jpeg":
        ext = "jpg"
    mime = (getattr(file_obj, "content_type", "") or "").lower()
    mime_ok = any(mime in _EXT_TO_MIME.get(t, set()) for t in allowed)
    ext_ok = bool(ext) and (ext in allowed or (ext == "jpeg" and "jpg" in allowed))
    if not ext_ok and not mime_ok:
        return False, f"{req.name}: invalid file type. Allowed: {', '.join(t.upper() for t in allowed)}."

    max_mb = getattr(req, "max_file_size_mb", None)
    if max_mb is not None:
        try:
            limit = float(max_mb)
        except (TypeError, ValueError):
            limit = 0
        if limit > 0:
            max_bytes = int(limit * 1024 * 1024)
            size = int(getattr(file_obj, "size", 0) or 0)
            if size > max_bytes:
                size_mb = size / 1024 / 1024
                return False, f"{req.name}: file is too large ({size_mb:.2f} MB). Max {limit:g} MB."
    return True, None


class EVisaUploadDocumentsAPIView(APIView):
    """Accept catalog DocumentRequirement uploads for the application's e-Visa service."""

    permission_classes = [permissions.AllowAny]
    parser_classes = [MultiPartParser, FormParser]

    @transaction.atomic
    def post(self, request):
        case_number = request.data.get("case_number", "").strip()
        email = request.data.get("email", "").strip()

        if not case_number:
            return api_error("case_number is required.", "VALIDATION_ERROR")
        if not _is_valid_email(email):
            return api_error("A valid email is required.", "VALIDATION_ERROR")

        app = find_evisa_application(case_number, select_related=("user", "service"))
        if not app:
            return api_error("Case not found.", "NOT_FOUND", status.HTTP_404_NOT_FOUND)
        if app.user.email != email:
            return api_error("Email does not match case owner.", "UNAUTHORIZED", status.HTTP_403_FORBIDDEN)
        if not app.payment_confirmed:
            return api_error("Payment confirmation required before upload.", "PAYMENT_REQUIRED", status.HTTP_400_BAD_REQUEST)

        service = app.service
        if not service:
            duration = "5-Year" if (getattr(app, "visa_duration", "") or "").find("5") >= 0 else "1-Year"
            service = get_or_create_evisa_service(duration)
            app.service = service
            app.save(update_fields=["service", "updated_at"])

        requirements = list(
            DocumentRequirement.objects.filter(service=service, is_active=True).order_by(
                "display_order", "id"
            )
        )
        if not requirements:
            return api_error(
                "No document requirements are configured for this e-Visa service. "
                "Ask an admin to add documents under Services → Documents.",
                "VALIDATION_ERROR",
            )

        uploaded_documents = []
        for req in requirements:
            file_obj = request.FILES.get(req.code)
            if not file_obj:
                if req.is_mandatory:
                    return api_error(f"{req.name} ({req.code}) is required.", "VALIDATION_ERROR")
                continue

            ok, err = _validate_uploaded_file_against_requirement(file_obj, req)
            if not ok:
                return api_error(err or f"{req.name} is invalid.", "VALIDATION_ERROR")

            doc_type = _map_requirement_code_to_document_type(req.code)
            rel_path, stored_name = store_encrypted_file(file_obj, app.file_number, req.code)
            document = Document.objects.create(
                application=app,
                document_type=doc_type,
                document_name=req.name or file_obj.name,
                original_filename=file_obj.name,
                stored_filename=stored_name,
                file_path=rel_path,
                is_encrypted=True,
                encryption_algorithm="AES-256-GCM",
                file_size=file_obj.size,
                mime_type=getattr(file_obj, "content_type", "application/octet-stream") or "application/octet-stream",
                verification_status="pending",
                verification_notes=f"requirement_code:{req.code}",
            )
            uploaded_documents.append(document)

        for file_obj in request.FILES.getlist("supporting_documents"):
            rel_path, stored_name = store_encrypted_file(file_obj, app.file_number, "support")
            document = Document.objects.create(
                application=app,
                document_type="other",
                document_name=file_obj.name,
                original_filename=file_obj.name,
                stored_filename=stored_name,
                file_path=rel_path,
                is_encrypted=True,
                encryption_algorithm="AES-256-GCM",
                file_size=file_obj.size,
                mime_type=getattr(file_obj, "content_type", "application/octet-stream") or "application/octet-stream",
                verification_status="pending",
            )
            uploaded_documents.append(document)

        if not uploaded_documents:
            return api_error("Upload at least one document.", "VALIDATION_ERROR")

        arrival = str(request.data.get("intended_arrival_date") or "").strip()
        if arrival:
            app.intended_arrival_date = arrival
        port = str(request.data.get("port_of_entry") or "").strip()
        if port:
            app.port_of_entry = port[:255]
        address = str(request.data.get("address_in_india") or "").strip()
        if address:
            app.address_in_india = address
        contact = str(request.data.get("emergency_contact") or "").strip()
        if contact:
            app.emergency_contact = contact[:255]

        additional_notes = str(
            request.data.get("additional_notes") or request.data.get("notes") or ""
        ).strip()
        update_fields = [
            "intended_arrival_date",
            "port_of_entry",
            "address_in_india",
            "emergency_contact",
            "current_stage",
            "application_status",
            "kanban_stage",
            "updated_at",
        ]
        if additional_notes:
            from uuid import uuid4

            from core.utils.customer_name import merge_notes_preserving_applicant

            # Persist notes into the shared Messages thread (admin Messages tab).
            existing_logs = app.audit_logs if isinstance(getattr(app, "audit_logs", None), list) else []
            already_recorded = False
            for log in reversed(existing_logs):
                if not isinstance(log, dict):
                    continue
                if str(log.get("action") or "").strip().lower() != "application_message":
                    continue
                metadata = log.get("metadata") if isinstance(log.get("metadata"), dict) else {}
                if str(metadata.get("sender") or "").strip().lower() != "customer":
                    continue
                if str(metadata.get("message_body") or "").strip() == additional_notes:
                    already_recorded = True
                break
            if not already_recorded:
                existing_logs = list(existing_logs)
                existing_logs.append(
                    {
                        "action": "application_message",
                        "timestamp": timezone.now().isoformat(),
                        "actor": f"customer:{app.user.email or app.user.id}",
                        "metadata": {
                            "message_id": str(uuid4()),
                            "thread_id": f"application-{app.id}",
                            "sender": "customer",
                            "message_body": additional_notes,
                            "subject": "Notes to FlyOCI team",
                            "is_read": False,
                            "read_by_staff_ids": [],
                        },
                    }
                )
                app.audit_logs = existing_logs
                app.notes = merge_notes_preserving_applicant(app.notes, additional_notes)
                update_fields.extend(["audit_logs", "notes"])

        app.current_stage = "docs_received"
        app.application_status = "under_review"
        app.kanban_stage = None
        app.save(update_fields=update_fields)

        _cancel_open_correction_followup_tasks(
            app,
            reason="Auto-cancelled: customer re-uploaded documents.",
        )
        from core.services.document_upload_notification_service import queue_document_upload_notification

        user_full_name = f"{app.user.first_name} {app.user.last_name}".strip() or app.user.email
        queue_document_upload_notification(
            application_id=app.id,
            document_ids=[document.id for document in uploaded_documents],
            user_name=user_full_name,
            file_number=app.file_number or app.reference_number,
            is_reupload=False,
        )

        return api_success(
            "Documents uploaded and encrypted successfully.",
            {
                "case_number": app.file_number,
                "current_stage": app.current_stage,
                "next_step": "in_preparation",
                "uploaded_count": len(uploaded_documents),
            },
            http_status=status.HTTP_201_CREATED,
        )


# // FLYOCI-FIX: BUG-5
def _resolve_evisa_correction_document(
    flagged_document_name: str,
    flagged_document_type: str = "",
) -> tuple[str, str, str]:
    """
    Map a flagged correction request to (document_type, display_name, storage_label).
    Accepts slugs ("proof_of_address") or labels ("Proof of Address").
    """
    type_slug = (flagged_document_type or "").strip().lower()
    name_raw = (flagged_document_name or "").strip()
    name_norm = name_raw.lower().replace(" ", "_")

    known_types = {choice[0]: choice[1] for choice in Document.DOCUMENT_TYPES}

    if type_slug in known_types:
        return type_slug, known_types[type_slug], f"{type_slug}_correction"

    if name_norm in known_types:
        return name_norm, known_types[name_norm], f"{name_norm}_correction"

    for slug, label in known_types.items():
        if name_raw.lower() == label.lower():
            return slug, label, f"{slug}_correction"

    aliases: dict[str, tuple[str, str]] = {
        "passport_bio_page": ("passport", "Passport"),
        "passport bio page": ("passport", "Passport"),
        "passport": ("passport", "Passport"),
        "applicant_photograph": ("photograph", "Photograph"),
        "applicant photograph": ("photograph", "Photograph"),
        "photo": ("photograph", "Photograph"),
        "photograph": ("photograph", "Photograph"),
        "proof of address": ("proof_of_address", "Proof of Address"),
        "proof_of_address": ("proof_of_address", "Proof of Address"),
        "old oci": ("old_oci", "Old OCI Card"),
        "old oci card": ("old_oci", "Old OCI Card"),
        "old_oci": ("old_oci", "Old OCI Card"),
        "birth certificate": ("birth_certificate", "Birth Certificate"),
        "birth_certificate": ("birth_certificate", "Birth Certificate"),
        "marriage certificate": ("marriage_certificate", "Marriage Certificate"),
        "marriage_certificate": ("marriage_certificate", "Marriage Certificate"),
        "divorce decree": ("divorce_decree", "Divorce Decree"),
        "divorce_decree": ("divorce_decree", "Divorce Decree"),
        "signature": ("signature", "Signature"),
        "affidavit": ("affidavit", "Affidavit"),
        "apostille": ("apostille", "Apostille"),
    }

    alias_key = name_raw.lower()
    if alias_key in aliases:
        slug, label = aliases[alias_key]
        return slug, label, f"{slug}_correction"

    if name_norm in aliases:
        slug, label = aliases[name_norm]
        return slug, label, f"{slug}_correction"

    fallback_label = name_raw or "Uploaded Document"
    return "other", fallback_label, "support_correction"


class EVisaCorrectionResubmitAPIView(APIView):
    permission_classes = [permissions.AllowAny]
    parser_classes = [MultiPartParser, FormParser]

    @transaction.atomic
    def post(self, request):
        case_number = request.data.get("case_number", "").strip()
        email = request.data.get("email", "").strip()
        flagged_document_name = request.data.get("flagged_document_name", "").strip()
        flagged_document_type = request.data.get("flagged_document_type", "").strip()
        uploaded_file = request.FILES.get("document")

        if not case_number:
            return api_error("case_number is required.", "VALIDATION_ERROR")
        if not _is_valid_email(email):
            return api_error("A valid email is required.", "VALIDATION_ERROR")
        if not flagged_document_name and not flagged_document_type:
            return api_error("flagged_document_name or flagged_document_type is required.", "VALIDATION_ERROR")
        if not uploaded_file:
            return api_error("document is required.", "VALIDATION_ERROR")

        app = find_evisa_application(case_number, select_related=("user",))
        if not app:
            return api_error("Case not found.", "NOT_FOUND", status.HTTP_404_NOT_FOUND)
        if app.user.email != email:
            return api_error("Email does not match case owner.", "UNAUTHORIZED", status.HTTP_403_FORBIDDEN)
        if app.current_stage != "correction_requested":
            return api_error("Case is not in correction requested stage.", "INVALID_STAGE", status.HTTP_400_BAD_REQUEST)

        document_type, display_name, storage_label = _resolve_evisa_correction_document(
            flagged_document_name,
            flagged_document_type,
        )

        rel_path, stored_name = store_encrypted_file(uploaded_file, app.file_number, storage_label)
        uploaded_file_name = Path(uploaded_file.name).name
        document = Document.objects.create(
            application=app,
            document_type=document_type,
            document_name=display_name,
            original_filename=uploaded_file_name,
            stored_filename=stored_name,
            file_path=rel_path,
            is_encrypted=True,
            encryption_algorithm="AES-256-GCM",
            file_size=uploaded_file.size,
            mime_type=getattr(uploaded_file, "content_type", "application/octet-stream"),
            verification_status="pending",
        )

        now_ts = timezone.now()
        app.last_reuploaded_at = now_ts

        from core.views import _all_flagged_documents_reuploaded

        all_reuploaded, uploaded_docs, missing_docs = _all_flagged_documents_reuploaded(app)
        app.flagged_documents = [*uploaded_docs, *missing_docs]

        if all_reuploaded:
            app.current_stage = "audit_pending"
            app.application_status = "reuploaded_pending_review"
            app.audit_result = "pending"
            app.correction_resubmitted_at = now_ts
            app.kanban_stage = None
            save_fields = [
                "current_stage",
                "application_status",
                "audit_result",
                "last_reuploaded_at",
                "correction_resubmitted_at",
                "kanban_stage",
                "flagged_documents",
                "updated_at",
            ]
            _cancel_open_correction_followup_tasks(
                app,
                reason="Auto-cancelled: customer re-uploaded documents.",
            )
        else:
            app.current_stage = "correction_requested"
            app.application_status = "correction_requested"
            save_fields = [
                "current_stage",
                "application_status",
                "last_reuploaded_at",
                "flagged_documents",
                "updated_at",
            ]

        app.save(update_fields=save_fields)

        from core.services.document_upload_notification_service import flush_document_upload_notification

        user_full_name = f"{app.user.first_name} {app.user.last_name}".strip() or app.user.email
        reupload_doc_ids: list[int] = [document.id]
        if app.correction_requested_at:
            reupload_doc_ids = list(
                Document.objects.filter(
                    application=app,
                    upload_date__gt=app.correction_requested_at,
                ).values_list("id", flat=True)
            ) or [document.id]

        flush_document_upload_notification(
            application_id=app.id,
            document_ids=reupload_doc_ids,
            user_name=user_full_name,
            file_number=app.file_number or app.reference_number,
            is_reupload=True,
        )

        success_message = (
            "All correction documents resubmitted successfully."
            if all_reuploaded
            else f"Document saved. Please upload {len(missing_docs)} remaining document(s)."
        )

        return api_success(
            success_message,
            {
                "case_number": app.file_number,
                "application_status": app.application_status,
                "current_stage": app.current_stage,
                "all_reuploaded": all_reuploaded,
                "remaining_count": len(missing_docs),
                "remaining_documents": missing_docs,
                "flagged_document_name": flagged_document_name,
                "document": {
                    "id": document.id,
                    "document_type": document.document_type,
                    "document_name": document.document_name,
                    "original_filename": document.original_filename,
                    "verification_status": document.verification_status,
                    "uploaded_at": document.upload_date,
                },
            },
            http_status=status.HTTP_201_CREATED,
        )


class TrackRequestOTPAPIView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        from core.recaptcha import captcha_error_response

        captcha_fail = captcha_error_response(request)
        if captcha_fail:
            return captcha_fail

        case_number = request.data.get("case_number", "").strip()
        email = request.data.get("email", "").strip()
        phone = request.data.get("phone", "").strip()

        if not case_number or not email or not phone:
            return api_error("case_number, registered email, and registered phone are required.", "VALIDATION_ERROR")
        if email and not _is_valid_email(email):
            return api_error("Enter a valid email address.", "VALIDATION_ERROR")

        app = find_application_by_case_id(case_number)
        if not app:
            return api_error("Case not found.", "NOT_FOUND", status.HTTP_404_NOT_FOUND)

        user_email = app.user.email if app.user and app.user.email else ""
        user_phone = _normalize_phone(app.user.phone_number if app.user and app.user.phone_number else "")
        normalized_phone = _normalize_phone(phone)
        matches_email = email.lower() == user_email.lower()
        if user_phone:
            matches_identity = matches_email and bool(normalized_phone and normalized_phone == user_phone)
        else:
            # Some non–e-visa apps never stored a phone on the user profile.
            matches_identity = matches_email

        if not matches_identity:
            return api_error("Registered email and phone must both match this case.", "UNAUTHORIZED", status.HTTP_403_FORBIDDEN)

        otp = generate_otp()
        app.tracking_otp = otp
        app.tracking_otp_expires = timezone.now() + timedelta(minutes=OTP_EXPIRY_MINUTES)
        app.save(update_fields=["tracking_otp", "tracking_otp_expires", "updated_at"])

        case_id = tracking_case_id(app)
        try:
            send_otp_email(user_email, case_id, otp, "Tracking Verification")
        except Exception:
            if settings.DEBUG:
                return api_success(
                    "Tracking OTP simulated (DEV mode: SMTP unavailable).",
                    {
                        "case_number": case_id,
                        "reference_number": app.reference_number,
                        "file_number": app.file_number,
                        "expires_in_minutes": OTP_EXPIRY_MINUTES,
                        **otp_timing_data(),
                    },
                )
            return api_error("Failed to send tracking OTP email. Check SMTP settings.", "SMTP_ERROR", status.HTTP_500_INTERNAL_SERVER_ERROR)

        return api_success(
            "Tracking OTP sent to email.",
            {
                "case_number": case_id,
                "reference_number": app.reference_number,
                "file_number": app.file_number,
                "masked_email": mask_email(user_email),
                "expires_in_minutes": OTP_EXPIRY_MINUTES,
                **otp_timing_data(),
            },
        )


class TrackVerifyOTPAPIView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        case_number = request.data.get("case_number", "").strip()
        otp = request.data.get("otp", "").strip()

        if not case_number or not _is_valid_otp(otp):
            return api_error("case_number and valid 6-digit otp are required.", "VALIDATION_ERROR")

        app = find_application_by_case_id(case_number, select_related=())
        if not app:
            return api_error("Case not found.", "NOT_FOUND", status.HTTP_404_NOT_FOUND)

        if app.tracking_otp != otp:
            return api_error("Invalid OTP.", "INVALID_OTP", status.HTTP_400_BAD_REQUEST)
        if not app.tracking_otp_expires or app.tracking_otp_expires < timezone.now():
            return api_error("OTP expired.", "OTP_EXPIRED", status.HTTP_400_BAD_REQUEST)

        case_id = tracking_case_id(app)
        return api_success(
            "OTP verified.",
            {
                "case_number": case_id,
                "reference_number": app.reference_number,
                "file_number": app.file_number,
                "tracking_token_hint": "Use this OTP in track endpoints query param ?otp=",
                "otp": otp,
            },
        )


class MagicLinkRequestAPIView(APIView):
    """
    Passwordless login: User requests magic link instead of OTP.
    Works for all service types (e-visa, OCI, apostille, passport, etc.).
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        from core.recaptcha import captcha_error_response

        captcha_fail = captcha_error_response(request)
        if captcha_fail:
            return captcha_fail

        email = request.data.get("email", "").strip()
        case_number = request.data.get("case_number", "").strip().upper()

        if not email:
            return api_error("Email is required.", "MISSING_EMAIL")
        if not _is_valid_email(email):
            return api_error("Enter a valid email address.", "VALIDATION_ERROR")

        # Legacy FO-ML identifiers should not be used for magic links.
        if case_number.startswith("FO-ML-"):
            case_number = ""

        app = None
        if case_number:
            app = find_application_by_case_id(case_number)
            if not app:
                return api_error("Case not found.", "NOT_FOUND", status.HTTP_404_NOT_FOUND)
            app_email = app.user.email if app.user and app.user.email else ""
            if app_email.lower() != email.lower():
                return api_error("Email does not match this registered case.", "UNAUTHORIZED", status.HTTP_403_FORBIDDEN)
        else:
            app = (
                Application.objects.filter(user__email__iexact=email)
                .exclude(file_number__startswith="FO-ML-")
                .select_related("user", "service")
                .order_by("-created_at")
                .first()
            )
            if not app:
                return api_error(
                    "This email is not registered for any application.",
                    "EMAIL_NOT_REGISTERED",
                    status.HTTP_404_NOT_FOUND,
                )

        # Generate magic link token
        magic_token = generate_magic_link_token()
        app.magic_link_token = magic_token
        app.magic_link_expires = timezone.now() + timedelta(minutes=MAGIC_LINK_EXPIRY_MINUTES)
        app.save(update_fields=["magic_link_token", "magic_link_expires", "updated_at"])

        case_id = tracking_case_id(app)
        # Send magic link via email
        try:
            send_magic_link_email(app.user.email, case_id, magic_token)
        except Exception:
            return api_error("Failed to send magic link email. Check SMTP settings.", "SMTP_ERROR", status.HTTP_500_INTERNAL_SERVER_ERROR)

        return api_success(
            "Magic link sent to email.",
            {
                "case_number": case_id,
                "reference_number": app.reference_number,
                "file_number": app.file_number,
                "masked_email": mask_email(app.user.email),
                "expires_in_minutes": MAGIC_LINK_EXPIRY_MINUTES,
                "message": "Check your email for the passwordless login link",
            },
        )




class MagicLinkVerifyAPIView(APIView):
    """
    Verify magic link token and create session.
    Replace traditional password login with this.
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        magic_token = request.data.get("magic_link", "").strip()

        if not magic_token:
            return api_error("Magic link is required.", "MISSING_TOKEN")
        if len(magic_token) < 20:
            return api_error("Magic link is invalid.", "INVALID_TOKEN", status.HTTP_401_UNAUTHORIZED)

        app = Application.objects.filter(magic_link_token=magic_token).select_related("user", "service").first()
        if not app:
            return api_error("Invalid magic link.", "INVALID_TOKEN", status.HTTP_401_UNAUTHORIZED)

        # Check expiry
        if not app.magic_link_expires or app.magic_link_expires < timezone.now():
            return api_error("Magic link expired.", "LINK_EXPIRED", status.HTTP_401_UNAUTHORIZED)

        # Keep magic link reusable within its expiry window.

        # Generate JWT tokens for user
        user = app.user
        if not user or not user.email:
            return api_error("User not found.", "NO_USER", status.HTTP_401_UNAUTHORIZED)

        auth_user = _ensure_auth_user_for_core_user(user)

        # Since we're bypassing password check with magic link, generate tokens manually.
        from rest_framework_simplejwt.tokens import RefreshToken
        refresh = RefreshToken.for_user(auth_user)

        # Update user's last activity
        user.last_activity = timezone.now()
        user.save(update_fields=["last_activity"])

        next_step, resume_url = _resolve_resume_route(app)
        case_id = tracking_case_id(app)

        # Always mint a tracking OTP so /track can open the dashboard when next_step is track.
        tracking_otp = generate_otp()
        app.tracking_otp = tracking_otp
        app.tracking_otp_expires = timezone.now() + timedelta(minutes=OTP_EXPIRY_MINUTES)
        app.save(update_fields=["tracking_otp", "tracking_otp_expires", "updated_at"])

        payload = {
            "user": {
                "id": auth_user.id,
                "username": auth_user.username,
                "email": auth_user.email,
                "first_name": auth_user.first_name,
                "last_name": auth_user.last_name,
            },
            "tokens": {
                "access": str(refresh.access_token),
                "refresh": str(refresh),
            },
            "case_number": case_id,
            "reference_number": app.reference_number,
            "file_number": app.file_number,
            "tracking_otp": tracking_otp,
            "tracking_otp_expires_in_minutes": OTP_EXPIRY_MINUTES,
            "next_step": next_step,
            "track_url": f"/track?case={case_id}",
            "resume_url": resume_url,
        }

        return api_success(
            "Logged in with magic link.",
            payload,
            status.HTTP_200_OK,
        )


class EVisaResumeAPIView(APIView):
    """Return stage and prefill data for a logged-in e-visa applicant."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        case_number = request.query_params.get("case", "").strip().upper()
        if not case_number:
            return api_error("case is required.", "VALIDATION_ERROR")

        app = (
            find_evisa_application(case_number, email=getattr(request.user, "email", None))
        )
        if not app:
            return api_error("Case not found.", "NOT_FOUND", status.HTTP_404_NOT_FOUND)

        next_step, resume_url = _resolve_resume_route(app)
        return api_success(
            "Resume data fetched.",
            {
                "case_number": app.file_number,
                "next_step": next_step,
                "resume_url": resume_url,
                "application_data": {
                    "case_number": app.file_number,
                    "application_status": app.application_status,
                    "unified_status": app.application_status,
                    "current_stage": app.current_stage,
                    "service_name": app.service.service_name if app.service else "",
                    "service_type": app.service.service_type if app.service else "",
                    "application_date": app.application_date,
                    "created_at": app.created_at,
                    "updated_at": app.updated_at,
                    "email_confirmed": bool(app.email_confirmed),
                    "payment_confirmed": bool(app.payment_confirmed),
                    "consent_captured": bool(app.consent_captured),
                    "audit_result": app.audit_result,
                    "auditor_notes": app.auditor_notes,
                    "flagged_documents": app.flagged_documents or [],
                    "correction_requested": app.current_stage == "correction_requested",
                    "correction_requested_at": app.correction_requested_at,
                    "correction_resubmitted_at": app.correction_resubmitted_at,
                    "upload_url": f"/indian-e-visa/upload?case={app.file_number}",
                },
                "registration_prefill": _registration_prefill_data(app),
            },
        )

