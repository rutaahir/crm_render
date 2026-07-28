"""Admin + public APIs for SMTP mail credentials."""

from __future__ import annotations

from django.db import transaction
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.views import APIView

from core.auth import StaffJWTAuthentication, StaffRolePermission
from core.mail_credentials import encrypt_mail_password, resolve_support_email
from core.models import MailCredential
from core.views import api_error, api_success


VALID_ROUTING_KEYS = {choice[0] for choice in MailCredential.ROUTING_CHOICES}


def _parse_bool(raw, default: bool = False) -> bool:
    if raw is None or raw == "":
        return default
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def mail_credential_payload(row: MailCredential) -> dict:
    return {
        "id": row.id,
        "label": row.label or "",
        "email": row.email,
        "smtp_host": row.smtp_host or "",
        "smtp_port": row.smtp_port,
        "routing_key": row.routing_key,
        "routing_label": dict(MailCredential.ROUTING_CHOICES).get(row.routing_key, row.routing_key),
        "is_default": bool(row.is_default),
        "is_active": bool(row.is_active),
        "has_password": row.has_password,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _normalize_email(raw) -> str:
    return str(raw or "").strip().lower()


def _parse_port(raw):
    if raw is None or raw == "":
        return None
    try:
        port = int(raw)
    except (TypeError, ValueError):
        raise ValueError("SMTP port must be a number.")
    if port < 1 or port > 65535:
        raise ValueError("SMTP port must be between 1 and 65535.")
    return port


def _ensure_single_default(preferred: MailCredential | None = None) -> None:
    qs = MailCredential.objects.filter(is_default=True, is_active=True)
    if preferred is not None:
        qs.exclude(pk=preferred.pk).update(is_default=False)
        if not preferred.is_default:
            preferred.is_default = True
            preferred.save(update_fields=["is_default", "updated_at"])
        return
    rows = list(qs.order_by("-updated_at", "id"))
    if len(rows) <= 1:
        return
    for row in rows[1:]:
        row.is_default = False
        row.save(update_fields=["is_default", "updated_at"])


class PublicSupportEmailAPIView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        email = resolve_support_email()
        return api_success("Support email loaded.", {"email": email})


class AdminMailCredentialListCreateAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_module = "email"

    def get(self, request):
        rows = MailCredential.objects.all().order_by("-is_default", "label", "email", "id")
        return api_success(
            "Mail credentials loaded.",
            {"credentials": [mail_credential_payload(row) for row in rows]},
        )

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        email = _normalize_email(data.get("email"))
        password = str(data.get("password") or "").strip()
        if not email:
            return api_error({"email": ["Mailbox email is required."]}, error_code="VALIDATION_ERROR")
        if not password:
            return api_error({"password": ["Password is required."]}, error_code="VALIDATION_ERROR")

        routing_key = str(data.get("routing_key") or MailCredential.ROUTING_SUPPORT).strip().lower()
        if routing_key not in VALID_ROUTING_KEYS:
            return api_error({"routing_key": ["Invalid routing key."]}, error_code="VALIDATION_ERROR")

        try:
            smtp_port = _parse_port(data.get("smtp_port"))
        except ValueError as exc:
            return api_error({"smtp_port": [str(exc)]}, error_code="VALIDATION_ERROR")

        is_default = _parse_bool(data.get("is_default"), default=False)
        if not MailCredential.objects.filter(is_default=True, is_active=True).exists():
            is_default = True

        with transaction.atomic():
            row = MailCredential.objects.create(
                label=str(data.get("label") or "").strip(),
                email=email,
                smtp_host=str(data.get("smtp_host") or "").strip(),
                smtp_port=smtp_port,
                password_encrypted=encrypt_mail_password(password),
                routing_key=routing_key,
                is_default=is_default,
                is_active=_parse_bool(data.get("is_active"), default=True),
            )
            if row.is_default:
                _ensure_single_default(row)

        return api_success(
            "Mailbox added.",
            {"credential": mail_credential_payload(row)},
            http_status=status.HTTP_201_CREATED,
        )


class AdminMailCredentialDetailAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_module = "email"

    def patch(self, request, credential_id: int):
        try:
            row = MailCredential.objects.get(pk=credential_id)
        except MailCredential.DoesNotExist:
            return api_error("Mailbox not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        data = request.data if isinstance(request.data, dict) else {}
        update_fields = ["updated_at"]

        if "label" in data:
            row.label = str(data.get("label") or "").strip()
            update_fields.append("label")

        if "email" in data:
            email = _normalize_email(data.get("email"))
            if not email:
                return api_error({"email": ["Mailbox email is required."]}, error_code="VALIDATION_ERROR")
            row.email = email
            update_fields.append("email")

        if "smtp_host" in data:
            row.smtp_host = str(data.get("smtp_host") or "").strip()
            update_fields.append("smtp_host")

        if "smtp_port" in data:
            try:
                row.smtp_port = _parse_port(data.get("smtp_port"))
            except ValueError as exc:
                return api_error({"smtp_port": [str(exc)]}, error_code="VALIDATION_ERROR")
            update_fields.append("smtp_port")

        if "routing_key" in data:
            routing_key = str(data.get("routing_key") or "").strip().lower()
            if routing_key not in VALID_ROUTING_KEYS:
                return api_error({"routing_key": ["Invalid routing key."]}, error_code="VALIDATION_ERROR")
            row.routing_key = routing_key
            update_fields.append("routing_key")

        if "password" in data:
            password = str(data.get("password") or "").strip()
            if password:
                row.password_encrypted = encrypt_mail_password(password)
                update_fields.append("password_encrypted")

        if "is_active" in data:
            row.is_active = _parse_bool(data.get("is_active"), default=row.is_active)
            update_fields.append("is_active")

        make_default = "is_default" in data and _parse_bool(data.get("is_default"), default=False)

        with transaction.atomic():
            if make_default:
                row.is_default = True
                if "is_default" not in update_fields:
                    update_fields.append("is_default")
            row.save(update_fields=list(dict.fromkeys(update_fields)))
            if make_default:
                _ensure_single_default(row)

        row.refresh_from_db()
        return api_success("Mailbox updated.", {"credential": mail_credential_payload(row)})

    def delete(self, request, credential_id: int):
        try:
            row = MailCredential.objects.get(pk=credential_id)
        except MailCredential.DoesNotExist:
            return api_error("Mailbox not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        was_default = row.is_default
        row.delete()
        if was_default:
            replacement = (
                MailCredential.objects.filter(is_active=True).order_by("-updated_at", "id").first()
            )
            if replacement:
                _ensure_single_default(replacement)

        return api_success("Mailbox deleted.", {"deleted": True})


class AdminMailCredentialSetDefaultAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_module = "email"

    def post(self, request, credential_id: int):
        try:
            row = MailCredential.objects.get(pk=credential_id)
        except MailCredential.DoesNotExist:
            return api_error("Mailbox not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        if not row.is_active:
            return api_error("Activate the mailbox before setting it as default.", error_code="VALIDATION_ERROR")

        with transaction.atomic():
            _ensure_single_default(row)

        row.refresh_from_db()
        return api_success(
            "Default mailbox updated.",
            {"credential": mail_credential_payload(row)},
        )
