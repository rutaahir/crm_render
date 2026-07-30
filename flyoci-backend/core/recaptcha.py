"""Google reCAPTCHA v2 verification for public forms."""

from __future__ import annotations

import logging
from typing import Any

import requests
from django.conf import settings
from rest_framework import status
from rest_framework.response import Response

logger = logging.getLogger(__name__)

GOOGLE_VERIFY_URL = "https://www.google.com/recaptcha/api/siteverify"


def get_recaptcha_secret() -> str:
    return (getattr(settings, "RECAPTCHA_SECRET_KEY", "") or "").strip()


def verify_recaptcha_token(token: str, remote_ip: str | None = None) -> tuple[bool, str]:
    """
    Verify a reCAPTCHA response token.

    Local/DEBUG: always accept (captcha bypassed for local development).
    Live: require a valid Google reCAPTCHA response when RECAPTCHA_SECRET_KEY is set.
    When secret is empty outside DEBUG, any non-empty token is accepted (keys not set yet).
    """
    if getattr(settings, "DEBUG", False):
        return True, ""

    cleaned = (token or "").strip()
    if not cleaned:
        return False, "Please complete the captcha."

    secret = get_recaptcha_secret()
    if not secret:
        return True, ""

    payload: dict[str, Any] = {"secret": secret, "response": cleaned}
    if remote_ip:
        payload["remoteip"] = remote_ip

    try:
        response = requests.post(GOOGLE_VERIFY_URL, data=payload, timeout=8)
        data = response.json() if response.content else {}
    except Exception:
        logger.exception("reCAPTCHA verification request failed")
        return False, "Captcha verification failed. Please try again."

    if not bool(data.get("success")):
        return False, "Captcha validation failed. Please try again."
    return True, ""


def _client_ip(request) -> str | None:
    forwarded = (request.META.get("HTTP_X_FORWARDED_FOR") or "").split(",")[0].strip()
    if forwarded:
        return forwarded
    return request.META.get("REMOTE_ADDR")


def captcha_error_response(request) -> Response | None:
    """Return an error Response if captcha fails, else None."""
    if getattr(settings, "DEBUG", False):
        return None

    token = (
        request.data.get("captcha_token")
        or request.data.get("recaptcha_token")
        or request.data.get("g-recaptcha-response")
        or ""
    )
    ok, message = verify_recaptcha_token(str(token), remote_ip=_client_ip(request))
    if ok:
        return None
    return Response(
        {
            "status": "error",
            "message": message,
            "error": {"code": "CAPTCHA_FAILED", "message": message},
        },
        status=status.HTTP_400_BAD_REQUEST,
    )
