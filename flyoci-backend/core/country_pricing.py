"""Resolve catalog checkout fees with optional CountryServiceOffering overrides.

Hub display (location_hub_api) is untouched — this module is for checkout / price API only.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from django.db.models import Q

from core.models import Country, CountryServiceOffering, Service


def _money(value: Any) -> str:
    if value is None or value == "":
        return "0.00"
    try:
        return f"{Decimal(str(value)):.2f}"
    except Exception:
        return "0.00"


def normalize_country_slug(value: str | None) -> str:
    return (value or "").strip().lower()


def slugify_loose(value: str) -> str:
    import re

    text = (value or "").strip().lower()
    aliases = {
        "united states": "usa",
        "united states of america": "usa",
        "us": "usa",
        "u.s.": "usa",
        "u.s.a.": "usa",
        "united kingdom": "uk",
        "great britain": "uk",
        "uae": "uae",
        "united arab emirates": "uae",
        "canadian-citizens": "canada",
        "canadian": "canada",
        "ca": "canada",
        "american-citizens": "usa",
        "british-citizens": "uk",
    }
    if text in aliases:
        return aliases[text]
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text


def get_active_country_offering(
    service: Service | None,
    country_slug: str | None,
) -> CountryServiceOffering | None:
    raw = (country_slug or "").strip()
    slug = normalize_country_slug(raw) or slugify_loose(raw)
    if not service or not (raw or slug):
        return None

    # Prefer exact hub slug match (e.g. usa, canada).
    offering = (
        CountryServiceOffering.objects.filter(
            service=service,
            country__slug=slug,
            country__is_active=True,
            is_active=True,
        )
        .select_related("country", "service")
        .first()
    )
    if offering is not None:
        return offering

    loose = slugify_loose(raw)
    return (
        CountryServiceOffering.objects.filter(
            service=service,
            country__is_active=True,
            is_active=True,
        )
        .filter(Q(country__name__iexact=raw) | Q(country__slug__iexact=loose))
        .select_related("country", "service")
        .first()
    )


def resolve_audit_fee_major(
    service: Service | None,
    country_slug: str | None = None,
) -> tuple[Decimal, str]:
    """Return (audit_fee major units, source)."""
    offering = get_active_country_offering(service, country_slug)
    if offering is not None and offering.audit_fee is not None:
        return Decimal(str(offering.audit_fee)), "country_override"

    if service is not None:
        amount = getattr(service, "audit_fee", None) or Decimal("0")
        return Decimal(str(amount)), "base"

    return Decimal("0"), "base"


def resolve_service_fee_major(
    service: Service | None,
    country_slug: str | None = None,
) -> tuple[Decimal, str]:
    """Return (service/base fee major units, source) for catalog checkout display & Order."""
    offering = get_active_country_offering(service, country_slug)
    if offering is not None:
        return Decimal(str(offering.service_fee or 0)), "country_override"

    if service is not None:
        amount = service.total_fee or service.base_fee or Decimal("0")
        return Decimal(str(amount)), "base"

    return Decimal("0"), "base"


def build_service_price_payload(service: Service, country_slug: str | None = None) -> dict:
    slug = normalize_country_slug(country_slug)
    offering = get_active_country_offering(service, slug) if slug else None

    if offering is not None:
        service_fee = Decimal(str(offering.service_fee or 0))
        if offering.audit_fee is not None:
            audit_fee = Decimal(str(offering.audit_fee))
        else:
            audit_fee = Decimal(str(service.audit_fee or 0))
        source = "country_override"
        country = offering.country
    else:
        service_fee = Decimal(str(service.total_fee or service.base_fee or 0))
        audit_fee = Decimal(str(service.audit_fee or 0))
        source = "base"
        country = Country.objects.filter(slug=slug, is_active=True).first() if slug else None

    return {
        "service_id": service.id,
        "service_type": service.service_type,
        "service_name": service.service_name,
        "country": country.slug if country else slug,
        "country_name": country.name if country else "",
        "base_fee": _money(service_fee),
        "service_fee": _money(service_fee),
        "audit_fee": _money(audit_fee),
        "total_fee": _money(service_fee),
        "source": source,
        "currency": "GBP",
    }
