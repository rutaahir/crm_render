"""Encryption helpers for encrypted document storage and labels."""

from __future__ import annotations

import base64
import hashlib
import secrets

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


def _fernet_key_bytes() -> bytes:
    """Return a valid Fernet key (url-safe base64, 32 bytes decoded)."""
    configured = (getattr(settings, "APOSTILLE_ENCRYPTION_KEY", "") or "").strip()
    if configured:
        raw = configured.encode("utf-8")
        try:
            Fernet(raw)  # validates key material
            return raw
        except (ValueError, TypeError):
            # Plain passphrase in env: derive a proper Fernet key (stable for this string).
            digest = hashlib.sha256(configured.encode("utf-8")).digest()
            return base64.urlsafe_b64encode(digest)
    digest = hashlib.sha256((settings.SECRET_KEY or "flyoci").encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def _fernet() -> Fernet:
    return Fernet(_fernet_key_bytes())


def encrypt_file(file_bytes: bytes) -> bytes:
    return _fernet().encrypt(file_bytes)


def decrypt_file(encrypted_bytes: bytes) -> bytes:
    try:
        return _fernet().decrypt(encrypted_bytes)
    except InvalidToken as exc:
        raise ValueError("Invalid or corrupted encrypted payload") from exc


def _aes256_key() -> bytes:
    configured = (getattr(settings, "DOCUMENT_AES256_KEY", "") or "").strip()
    if configured:
        try:
            raw = base64.urlsafe_b64decode(configured.encode("utf-8"))
            if len(raw) == 32:
                return raw
        except Exception:
            pass
        return hashlib.sha256(configured.encode("utf-8")).digest()
    return hashlib.sha256((settings.SECRET_KEY or "flyoci").encode("utf-8")).digest()


def encrypt_text_aes256(text: str) -> str:
    if not text:
        return ""
    aesgcm = AESGCM(_aes256_key())
    nonce = secrets.token_bytes(12)
    encrypted = aesgcm.encrypt(nonce, text.encode("utf-8"), None)
    return base64.urlsafe_b64encode(nonce + encrypted).decode("utf-8")


def decrypt_text_aes256(token: str) -> str:
    if not token:
        return ""
    raw = base64.urlsafe_b64decode(token.encode("utf-8"))
    if len(raw) <= 12:
        return ""
    nonce, ciphertext = raw[:12], raw[12:]
    aesgcm = AESGCM(_aes256_key())
    return aesgcm.decrypt(nonce, ciphertext, None).decode("utf-8")
