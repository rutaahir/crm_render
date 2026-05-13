"""Helpers for Apostille public/admin flows (no new models)."""

from __future__ import annotations

import logging
import secrets
from decimal import Decimal
from pathlib import Path
from typing import Any

from django.conf import settings
from django.utils import timezone

from core.encryption import encrypt_file
from core.models import Application, Document, User

logger = logging.getLogger(__name__)


def generate_fo_reference_number() -> str:
    """Next FO-YYYYMM-##### for this month; uses numeric suffix, not row id (avoids collisions)."""
    prefix = timezone.now().strftime("FO-%Y%m")
    needle = f"{prefix}-"
    max_seq = 0
    for ref in Application.objects.filter(reference_number__startswith=needle).values_list("reference_number", flat=True):
        try:
            suffix = str(ref).rsplit("-", 1)[-1]
            max_seq = max(max_seq, int(suffix, 10))
        except (ValueError, IndexError):
            continue
    return f"{needle}{max_seq + 1:05d}"


def append_audit_log(app: Application, action: str, actor: str, metadata: dict | None = None) -> None:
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


def generate_apostille_file_number() -> str:
    year = timezone.now().strftime("%Y")
    for _ in range(100):
        suffix = secrets.token_hex(2).upper()
        candidate = f"FLY-APO-{year}-{suffix}"
        if not Application.objects.filter(file_number=candidate).exists():
            return candidate
    return f"FLY-APO-{year}-{secrets.token_hex(4).upper()}"


def map_apostille_document_type(slug: str) -> str:
    normalized = (slug or "").strip().lower().replace("-", "_")
    mapping = {
        "birth_certificate": "birth_certificate",
        "marriage_certificate": "marriage_certificate",
        "degree_certificate": "other",
        "affidavit": "affidavit",
        "police_certificate": "other",
        "power_of_attorney": "other",
        "other": "other",
    }
    return mapping.get(normalized, "other")


def _store_apostille_encrypted_file(uploaded_file, folder: str, label: str) -> tuple[str, str, int | None]:
    base_dir = Path(settings.MEDIA_ROOT) / "encrypted" / folder
    base_dir.mkdir(parents=True, exist_ok=True)
    file_name = Path(getattr(uploaded_file, "name", "") or "upload").name
    safe_name = file_name.replace(" ", "_")
    out_name = f"{label}_{timezone.now().strftime('%Y%m%d%H%M%S')}_{secrets.token_hex(8)}_{safe_name}.apostille.enc"
    full_path = base_dir / out_name
    raw = uploaded_file.read()
    enc = encrypt_file(raw)
    full_path.write_bytes(enc)
    media_resolved = Path(settings.MEDIA_ROOT).resolve()
    full_resolved = full_path.resolve()
    try:
        rel_path = Path("uploads") / full_resolved.relative_to(media_resolved)
    except ValueError:
        rel_path = Path("uploads") / "encrypted" / folder / out_name
    return str(rel_path).replace("\\", "/"), out_name, len(raw)


def save_apostille_document(
    application: Application,
    uploaded_file,
    *,
    label: str,
    document_type_slug: str,
    friendly_name: str = "",
) -> Document:
    folder = (application.file_number or application.reference_number or "unknown").strip()
    storage_path, stored_name, size = _store_apostille_encrypted_file(uploaded_file, folder, label)
    resolved_type = map_apostille_document_type(document_type_slug)
    orig_name = Path(getattr(uploaded_file, "name", "") or "").name or stored_name
    display = (friendly_name or orig_name).strip() or orig_name
    doc = Document.objects.create(
        application=application,
        document_type=resolved_type,
        document_name=display,
        original_filename=orig_name,
        stored_filename=stored_name,
        file_path=storage_path,
        is_encrypted=True,
        encryption_algorithm="Fernet",
        file_size=size,
        mime_type=getattr(uploaded_file, "content_type", "") or "",
        verification_status="pending",
    )
    full = resolve_document_full_path(storage_path)
    if not full.exists():
        logger.warning(
            "Apostille document saved to DB but file not found on disk: %s (full path: %s)",
            storage_path,
            full,
        )
    return doc


def get_or_create_user_for_apostille(email: str, full_name: str, phone: str, country: str) -> User:
    email = email.strip().lower()
    first_name = ""
    last_name = ""
    if full_name.strip():
        parts = full_name.strip().split()
        first_name = parts[0]
        last_name = " ".join(parts[1:]) if len(parts) > 1 else ""
    user, _ = User.objects.get_or_create(
        email=email,
        defaults={
            "first_name": first_name,
            "last_name": last_name,
            "phone_number": (phone or "").strip(),
            "country": (country or "").strip(),
        },
    )
    updates: list[str] = []
    if first_name and not user.first_name:
        user.first_name = first_name
        updates.append("first_name")
    if last_name and not user.last_name:
        user.last_name = last_name
        updates.append("last_name")
    if phone.strip() and not user.phone_number:
        user.phone_number = phone.strip()
        updates.append("phone_number")
    if country.strip() and not user.country:
        user.country = country.strip()
        updates.append("country")
    if updates:
        updates.append("updated_at")
        user.save(update_fields=updates)
    return user


def is_apostille_application(app: Application | None) -> bool:
    if not app:
        return False
    st = (getattr(getattr(app, "service", None), "service_type", "") or "").strip().lower()
    return "apostille" in st or "apostille" in str(app.notes or "").lower()


def resolve_apostille_service():
    from core.models import Service

    return (
        Service.objects.filter(is_active=True, service_type="apostille").order_by("id").first()
        or Service.objects.filter(is_active=True, service_name__icontains="apostille").order_by("id").first()
    )


def build_precheck_notes(
    *,
    country_of_issue: str,
    document_type: str,
    purpose: str,
    is_notarised: str,
    number_of_documents: str,
    additional_notes: str,
) -> str:
    lines = [
        "APOSTILLE PRE-CHECK",
        f"Country of issue: {country_of_issue or '—'}",
        f"Document type: {document_type or '—'}",
        f"Purpose: {purpose or '—'}",
        f"Notarised: {is_notarised or '—'}",
        f"Number of documents: {number_of_documents or '—'}",
    ]
    if (additional_notes or "").strip():
        lines.append(f"Additional notes: {additional_notes.strip()}")
    return "\n".join(lines)


def public_status_logs(app: Application) -> list[dict[str, Any]]:
    logs = app.audit_logs if isinstance(getattr(app, "audit_logs", []), list) else []
    out: list[dict[str, Any]] = []
    for entry in logs:
        if not isinstance(entry, dict):
            continue
        action = str(entry.get("action") or "").strip()
        if action in {"application_message", "application_messages_listed"}:
            continue
        out.append(
            {
                "action": action,
                "timestamp": str(entry.get("timestamp") or ""),
                "actor": str(entry.get("actor") or ""),
                "metadata": entry.get("metadata") if isinstance(entry.get("metadata"), dict) else {},
            }
        )
    return out


def extract_messages_from_audit_logs(app: Application) -> list[dict[str, Any]]:
    logs = app.audit_logs if isinstance(getattr(app, "audit_logs", []), list) else []
    messages: list[dict[str, Any]] = []
    for entry in logs:
        if not isinstance(entry, dict):
            continue
        if str(entry.get("action") or "").strip().lower() != "application_message":
            continue
        meta = entry.get("metadata") if isinstance(entry.get("metadata"), dict) else {}
        messages.append(
            {
                "sender": str(meta.get("sender") or "team"),
                "subject": str(meta.get("subject") or "").strip(),
                "message": str(meta.get("message_body") or meta.get("message") or "").strip(),
                "created_at": str(entry.get("timestamp") or ""),
                "is_read": bool(meta.get("is_read", False)),
            },
        )
    messages.sort(key=lambda m: m.get("created_at") or "")
    return messages


def mark_admin_messages_read(app: Application) -> None:
    logs = app.audit_logs if isinstance(getattr(app, "audit_logs", []), list) else []
    changed = False
    for entry in logs:
        if not isinstance(entry, dict):
            continue
        if str(entry.get("action") or "").strip().lower() != "application_message":
            continue
        meta = entry.get("metadata")
        if not isinstance(meta, dict):
            continue
        sender = str(meta.get("sender") or "").strip().lower()
        if sender in {"team", "admin", "staff", "case_manager"} and not meta.get("is_read"):
            meta["is_read"] = True
            changed = True
    if changed:
        app.audit_logs = logs
        app.save(update_fields=["audit_logs", "updated_at"])


def payment_verified_for_public(app: Application) -> bool:
    return bool(app.payment_confirmed) or str(app.full_payment_status or "").lower() == "paid"


def apostille_document_type_from_logs(app: Application) -> str:
    logs = app.audit_logs if isinstance(getattr(app, "audit_logs", []), list) else []
    for entry in reversed(logs):
        if not isinstance(entry, dict):
            continue
        if str(entry.get("action") or "").strip() != "apostille_precheck_submitted":
            continue
        meta = entry.get("metadata") if isinstance(entry.get("metadata"), dict) else {}
        dt = str(meta.get("document_type") or "").strip()
        if dt:
            return dt
    return ""


def quoted_fee_decimal(app: Application) -> Decimal | None:
    if app.quoted_fee is not None:
        return app.quoted_fee
    if app.quote_amount_pence is not None:
        return Decimal(app.quote_amount_pence) / Decimal(100)
    return None


def resolve_document_full_path(file_path: str) -> Path:
    normalized = (file_path or "").replace("\\", "/").strip().lstrip("/")
    if not normalized:
        return Path("")
    # Strip uploads/ prefix then resolve against MEDIA_ROOT
    if normalized.startswith("uploads/"):
        rel = normalized[len("uploads/") :]
    else:
        rel = normalized
    candidate = (Path(settings.MEDIA_ROOT) / rel).resolve()
    return candidate
