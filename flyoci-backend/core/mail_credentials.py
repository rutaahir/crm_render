"""Helpers to resolve admin-managed SMTP mailboxes."""

from __future__ import annotations

from dataclasses import dataclass

from django.conf import settings

from core.encryption import decrypt_text_aes256, encrypt_text_aes256


@dataclass(frozen=True)
class ResolvedSmtpCredentials:
    email: str
    password: str
    host: str
    port: int
    use_tls: bool
    use_ssl: bool


def encrypt_mail_password(password: str) -> str:
    return encrypt_text_aes256((password or "").strip())


def decrypt_mail_password(token: str) -> str:
    if not (token or "").strip():
        return ""
    try:
        return decrypt_text_aes256(token)
    except Exception:
        return ""


def get_active_default_mailbox():
    from core.models import MailCredential

    return (
        MailCredential.objects.filter(is_active=True, is_default=True)
        .order_by("-updated_at", "id")
        .first()
    )


def get_support_mailbox():
    from core.models import MailCredential

    row = (
        MailCredential.objects.filter(is_active=True, routing_key=MailCredential.ROUTING_SUPPORT)
        .order_by("-is_default", "-updated_at", "id")
        .first()
    )
    if row:
        return row
    return get_active_default_mailbox()


def resolve_default_from_email() -> str:
    row = get_active_default_mailbox()
    if row and (row.email or "").strip():
        return row.email.strip()
    return getattr(settings, "DEFAULT_FROM_EMAIL", "") or ""


def resolve_support_email(fallback: str = "support@flyoci.com") -> str:
    row = get_support_mailbox()
    if row and (row.email or "").strip():
        return row.email.strip()
    return fallback


def resolve_smtp_credentials() -> ResolvedSmtpCredentials | None:
    """
    Return SMTP settings from the active default mailbox when a password is set.
    Otherwise None — callers should fall back to EMAIL_* settings.
    """
    row = get_active_default_mailbox()
    if not row:
        return None
    password = decrypt_mail_password(row.password_encrypted)
    if not password:
        return None

    host = (row.smtp_host or "").strip() or getattr(settings, "EMAIL_HOST", "smtp.gmail.com")
    port = int(row.smtp_port or getattr(settings, "EMAIL_PORT", 587) or 587)
    use_ssl = port == 465
    use_tls = (not use_ssl) and bool(getattr(settings, "EMAIL_USE_TLS", True))
    if row.smtp_port:
        # Explicit port: prefer conventional TLS/SSL mapping.
        use_ssl = port == 465
        use_tls = port == 587 or (not use_ssl and bool(getattr(settings, "EMAIL_USE_TLS", True)))

    return ResolvedSmtpCredentials(
        email=(row.email or "").strip(),
        password=password,
        host=host,
        port=port,
        use_tls=use_tls and not use_ssl,
        use_ssl=use_ssl,
    )
