"""Helpers for creating and verifying Razorpay payment orders."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from decimal import Decimal
from urllib import error as urllib_error
from urllib import request as urllib_request

from django.conf import settings


def to_minor_units(amount: Decimal | str | int, currency: str) -> int:
    """Convert a major currency amount into the smallest currency unit."""
    currency_code = (currency or "").upper()
    zero_decimal_currencies = {"JPY", "KRW", "VND"}
    normalized_amount = Decimal(str(amount))

    if currency_code in zero_decimal_currencies:
        return int(normalized_amount.quantize(Decimal("1")))

    return int((normalized_amount * Decimal("100")).quantize(Decimal("1")))


def to_major_units(amount_minor: int, currency: str) -> Decimal:
    """Convert a minor currency amount into a major currency amount."""
    currency_code = (currency or "").upper()
    zero_decimal_currencies = {"JPY", "KRW", "VND"}

    if currency_code in zero_decimal_currencies:
        return Decimal(amount_minor)

    return Decimal(amount_minor) / Decimal("100")


def create_razorpay_order(amount_minor: int, currency: str, receipt: str, notes: dict) -> dict:
    """Create a Razorpay order using the platform API."""
    if not settings.RAZORPAY_KEY_ID or not settings.RAZORPAY_KEY_SECRET:
        raise ValueError("Razorpay keys are not configured.")

    payload = {
        "amount": amount_minor,
        "currency": currency,
        "receipt": receipt,
        "notes": notes,
    }
    auth_token = base64.b64encode(
        f"{settings.RAZORPAY_KEY_ID}:{settings.RAZORPAY_KEY_SECRET}".encode("utf-8")
    ).decode("utf-8")

    request = urllib_request.Request(
        "https://api.razorpay.com/v1/orders",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Basic {auth_token}",
        },
        method="POST",
    )

    try:
        with urllib_request.urlopen(request, timeout=settings.RAZORPAY_TIMEOUT_SECONDS) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib_error.HTTPError as exc:
        details = exc.read().decode("utf-8", errors="ignore")
        raise ValueError(f"Razorpay order creation failed: {details}") from exc


def verify_razorpay_signature(order_id: str, payment_id: str, signature: str) -> bool:
    """Verify a Razorpay payment signature."""
    if not settings.RAZORPAY_KEY_SECRET:
        return False

    payload = f"{order_id}|{payment_id}".encode("utf-8")
    expected_signature = hmac.new(
        settings.RAZORPAY_KEY_SECRET.encode("utf-8"),
        payload,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected_signature, signature)