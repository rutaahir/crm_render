"""Fernet helpers for Apostille document encryption (optional dedicated key)."""

from __future__ import annotations

import base64
import hashlib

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
