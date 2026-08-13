"""Stripe Checkout helpers for FlyOCI payments."""

from __future__ import annotations

import time
from urllib.parse import quote

import stripe
from django.conf import settings

from core.currency_helper import to_major_units, to_minor_units

__all__ = [
    "to_major_units",
    "to_minor_units",
    "create_stripe_checkout_session",
    "retrieve_stripe_checkout_session",
    "verify_stripe_checkout_session",
    "build_stripe_return_urls",
]


def _configure_stripe() -> None:
    secret_key = (getattr(settings, "STRIPE_SECRET_KEY", "") or "").strip()
    if not secret_key:
        raise ValueError("Stripe secret key is not configured.")
    stripe.api_key = secret_key


def _stripe_metadata(metadata_obj) -> dict[str, str]:
    """Normalize Stripe metadata objects to a plain string dict."""
    if not metadata_obj:
        return {}
    if hasattr(metadata_obj, "to_dict"):
        raw = metadata_obj.to_dict()
    elif isinstance(metadata_obj, dict):
        raw = metadata_obj
    else:
        return {}
    return {str(key): str(value) for key, value in raw.items()}


def create_stripe_checkout_session(
    *,
    amount_minor: int,
    currency: str,
    product_name: str,
    metadata: dict,
    success_url: str,
    cancel_url: str,
    customer_email: str = "",
) -> dict:
    """Create a Stripe Checkout Session and return order-like payload."""
    _configure_stripe()

    currency_code = (currency or "GBP").strip().lower()
    if amount_minor <= 0:
        raise ValueError("Payment amount must be greater than zero.")

    session_kwargs: dict = {
        "mode": "payment",
        "line_items": [
            {
                "price_data": {
                    "currency": currency_code,
                    "product_data": {"name": product_name},
                    "unit_amount": amount_minor,
                },
                "quantity": 1,
            }
        ],
        "metadata": {str(key): str(value) for key, value in (metadata or {}).items()},
        "success_url": success_url,
        "cancel_url": cancel_url,
    }
    if customer_email:
        session_kwargs["customer_email"] = customer_email.strip()

    try:
        session = stripe.checkout.Session.create(**session_kwargs)
    except stripe.error.StripeError as exc:
        raise ValueError(str(exc.user_message or exc)) from exc
    return {
        "id": session.id,
        "url": session.url,
        "amount": amount_minor,
        "currency": currency_code.upper(),
        "receipt": metadata.get("reference_number") or metadata.get("purpose") or session.id,
    }


def retrieve_stripe_checkout_session(session_id: str) -> dict:
    """Fetch an existing Checkout Session (e.g. to recover checkout_url)."""
    _configure_stripe()
    session_id = (session_id or "").strip()
    if not session_id:
        raise ValueError("Stripe session id is required.")
    try:
        session = stripe.checkout.Session.retrieve(session_id)
    except stripe.error.StripeError as exc:
        raise ValueError(str(exc.user_message or exc)) from exc
    return {
        "id": session.id,
        "url": session.url,
        "amount": int(session.amount_total or 0),
        "currency": str(session.currency or "").upper(),
        "receipt": session.id,
    }


def verify_stripe_checkout_session(
    session_id: str,
    *,
    expected_reference: str = "",
    expected_purpose: str = "",
) -> dict:
    """Retrieve a paid Checkout Session and return normalized payment details."""
    _configure_stripe()

    session_id = (session_id or "").strip()
    if not session_id or "CHECKOUT_SESSION_ID" in session_id:
        raise ValueError("Stripe session id is required.")

    session = None
    for attempt in range(6):
        try:
            session = stripe.checkout.Session.retrieve(session_id, expand=["payment_intent"])
        except stripe.error.StripeError as exc:
            raise ValueError(str(exc.user_message or exc)) from exc
        if session.payment_status == "paid":
            break
        if attempt < 5:
            time.sleep(1.5)

    if not session or session.payment_status != "paid":
        raise ValueError("Payment is not completed.")

    metadata = _stripe_metadata(session.metadata)
    if expected_reference:
        meta_ref = str(metadata.get("reference_number") or "").strip().upper()
        expected_ref = str(expected_reference).strip().upper()
        if meta_ref != expected_ref:
            raise ValueError("Payment reference does not match this application.")
    if expected_purpose:
        meta_purpose = str(metadata.get("purpose") or "").strip()
        if meta_purpose != str(expected_purpose).strip():
            raise ValueError("Payment purpose does not match this request.")

    payment_intent = session.payment_intent
    if hasattr(payment_intent, "id"):
        payment_id = str(payment_intent.id)
    else:
        payment_id = str(payment_intent or session.id)

    return {
        "session_id": session.id,
        "payment_id": payment_id,
        "amount_total": int(session.amount_total or 0),
        "currency": str(session.currency or "").upper(),
        "metadata": metadata,
    }


def build_stripe_return_urls(path: str, *, reference_number: str = "", extra_query: dict | None = None) -> tuple[str, str]:
    """Build success/cancel URLs for Stripe Checkout redirects.

    Cancel URLs keep the same reference + extra query (e.g. resume=1) so abandoning
    checkout returns the customer to their case instead of a dead "not found" page.
    """
    base = getattr(settings, "FRONTEND_BASE_URL", "http://localhost:3000").rstrip("/")
    session_placeholder = "{CHECKOUT_SESSION_ID}"

    def _encode_query(*, include_session: bool = False, canceled: bool = False) -> str:
        parts: list[str] = []
        if include_session:
            parts.append(f"stripe_session_id={session_placeholder}")
        if reference_number:
            parts.append(f"reference={quote(str(reference_number).strip())}")
        if canceled:
            parts.append("canceled=1")
        if extra_query:
            for key, value in extra_query.items():
                key_s = str(key).strip()
                if not key_s or key_s.lower() in {"canceled", "cancelled", "stripe_session_id", "session_id"}:
                    continue
                if canceled and key_s.lower() == "payment_kind":
                    # Cancel is not a paid return — don't trigger verify handlers.
                    continue
                parts.append(f"{quote(key_s)}={quote(str(value))}")
        return "&".join(parts)

    success_query = _encode_query(include_session=True, canceled=False)
    cancel_query = _encode_query(include_session=False, canceled=True)
    success_url = f"{base}{path}?{success_query}" if success_query else f"{base}{path}"
    cancel_url = f"{base}{path}?{cancel_query}" if cancel_query else f"{base}{path}"
    return success_url, cancel_url
