"""Public + admin APIs for geographic country/city service hub pages."""

from __future__ import annotations

from decimal import Decimal

from django.db import transaction
from django.db.models import Prefetch
from django.utils.text import slugify
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.views import APIView

from core.auth import StaffJWTAuthentication, StaffRolePermission
from core.models import (
    City,
    CityServiceOffering,
    Country,
    CountryServiceOffering,
    DocumentRequirement,
    Service,
)
from core.views import api_error, api_success


def _money(value) -> str | None:
    if value is None:
        return None
    try:
        return f"{Decimal(value):.2f}"
    except Exception:
        return None


def _serialize_country(country: Country, *, include_cities: bool = False) -> dict:
    payload = {
        "id": country.id,
        "name": country.name,
        "slug": country.slug,
        "currency_code": country.currency_code,
        "currency_symbol": country.currency_symbol,
        "is_active": country.is_active,
        "display_order": country.display_order,
    }
    if include_cities:
        cities = getattr(country, "_prefetched_objects_cache", {}).get("cities")
        if cities is None:
            cities = country.cities.filter(is_active=True).order_by("display_order", "name")
        payload["cities"] = [
            {
                "id": city.id,
                "name": city.name,
                "slug": city.slug,
                "is_active": city.is_active,
                "display_order": city.display_order,
            }
            for city in cities
            if city.is_active
        ]
    return payload


def _serialize_city(city: City) -> dict:
    return {
        "id": city.id,
        "name": city.name,
        "slug": city.slug,
        "is_active": city.is_active,
        "display_order": city.display_order,
        "country_slug": city.country.slug if city.country_id else "",
    }


def _serialize_docs(service) -> list[dict]:
    docs = getattr(service, "document_requirements", None)
    if docs is None:
        return []
    rows = docs.all() if hasattr(docs, "all") else docs
    return [
        {
            "name": doc.name,
            "description": doc.description or "",
            "is_mandatory": doc.is_mandatory,
            "display_order": doc.display_order,
        }
        for doc in rows
        if getattr(doc, "is_active", True)
    ]


def _serialize_service(service) -> dict:
    category = getattr(service, "category", None)
    return {
        "id": service.id,
        "service_name": service.service_name,
        "service_type": service.service_type,
        "description": service.description or "",
        "category": (
            {
                "id": category.id,
                "name": category.name,
                "slug": category.slug,
            }
            if category
            else None
        ),
        "documents": _serialize_docs(service),
    }


def _offering_payload(
    *,
    service,
    govt_fee,
    service_fee,
    processing_time: str,
    validity: str,
    is_popular: bool,
    display_order: int,
    fee_source: str,
) -> dict:
    govt = _money(govt_fee)
    svc = _money(service_fee) or "0.00"
    total = None
    try:
        g = Decimal(govt) if govt is not None else Decimal("0")
        s = Decimal(svc)
        total = f"{(g + s):.2f}"
    except Exception:
        total = svc
    return {
        "service": _serialize_service(service),
        "govt_fee": govt,
        "service_fee": svc,
        "total_fee": total,
        "processing_time": processing_time or "",
        "validity": validity or "",
        "is_popular": bool(is_popular),
        "display_order": display_order,
        "fee_source": fee_source,
    }


def _country_offerings_qs(country: Country):
    return (
        CountryServiceOffering.objects.filter(country=country, is_active=True, service__is_active=True)
        .select_related("service", "service__category")
        .prefetch_related(
            Prefetch(
                "service__document_requirements",
                queryset=DocumentRequirement.objects.filter(is_active=True).order_by("display_order", "id"),
            )
        )
        .order_by("display_order", "id")
    )


class PublicHubCountriesAPIView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        countries = (
            Country.objects.filter(is_active=True)
            .prefetch_related(
                Prefetch(
                    "cities",
                    queryset=City.objects.filter(is_active=True).order_by("display_order", "name"),
                )
            )
            .order_by("display_order", "name")
        )
        return api_success(
            "Service hub countries",
            {"countries": [_serialize_country(c, include_cities=True) for c in countries]},
        )


class PublicCountryHubServicesAPIView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, country_slug: str):
        country = Country.objects.filter(slug=country_slug, is_active=True).first()
        if not country:
            return api_error("Country not found", error_code="NOT_FOUND", http_status=404)

        offerings = [
            _offering_payload(
                service=row.service,
                govt_fee=row.govt_fee,
                service_fee=row.service_fee,
                processing_time=row.processing_time,
                validity=row.validity,
                is_popular=row.is_popular,
                display_order=row.display_order,
                fee_source="country",
            )
            for row in _country_offerings_qs(country)
        ]

        cities = list(
            country.cities.filter(is_active=True).order_by("display_order", "name").values(
                "id", "name", "slug", "display_order"
            )
        )

        return api_success(
            "Country service hub",
            {
                "country": _serialize_country(country),
                "cities": cities,
                "offerings": offerings,
            },
        )


class PublicCityHubServicesAPIView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, country_slug: str, city_slug: str):
        country = Country.objects.filter(slug=country_slug, is_active=True).first()
        if not country:
            return api_error("Country not found", error_code="NOT_FOUND", http_status=404)

        city = (
            City.objects.filter(slug=city_slug, country=country, is_active=True)
            .select_related("country")
            .first()
        )
        if not city:
            return api_error("City not found", error_code="NOT_FOUND", http_status=404)

        country_rows = list(_country_offerings_qs(country))
        # Include inactive overrides so a city can hide a country service locally.
        city_overrides = {
            row.service_id: row
            for row in CityServiceOffering.objects.filter(city=city).select_related(
                "service", "service__category"
            )
        }
        city_rows = [
            row
            for row in city_overrides.values()
            if row.is_active and row.service_id and getattr(row.service, "is_active", True)
        ]
        # Prefetch docs on services used
        for row in country_rows:
            _ = row.service
        offerings: list[dict] = []
        seen_service_ids: set[int] = set()

        for row in country_rows:
            override = city_overrides.get(row.service_id)
            if override is not None and not override.is_active:
                # Explicitly disabled for this city only
                seen_service_ids.add(row.service_id)
                continue
            if override is not None and override.is_active:
                offerings.append(
                    _offering_payload(
                        service=row.service,
                        govt_fee=override.govt_fee,
                        service_fee=override.service_fee,
                        processing_time=override.processing_time,
                        validity=override.validity,
                        is_popular=override.is_popular,
                        display_order=override.display_order or row.display_order,
                        fee_source="city",
                    )
                )
            else:
                offerings.append(
                    _offering_payload(
                        service=row.service,
                        govt_fee=row.govt_fee,
                        service_fee=row.service_fee,
                        processing_time=row.processing_time,
                        validity=row.validity,
                        is_popular=row.is_popular,
                        display_order=row.display_order,
                        fee_source="country",
                    )
                )
            seen_service_ids.add(row.service_id)

        for row in city_rows:
            if row.service_id in seen_service_ids:
                continue
            offerings.append(
                _offering_payload(
                    service=row.service,
                    govt_fee=row.govt_fee,
                    service_fee=row.service_fee,
                    processing_time=row.processing_time,
                    validity=row.validity,
                    is_popular=row.is_popular,
                    display_order=row.display_order,
                    fee_source="city",
                )
            )

        offerings.sort(key=lambda item: (item.get("display_order") or 0, item["service"]["service_name"]))

        return api_success(
            "City service hub",
            {
                "country": _serialize_country(country),
                "city": _serialize_city(city),
                "offerings": offerings,
            },
        )


# ── Admin console CRUD (Next.js /admin/service-hubs) ─────────────────────────


def _admin_city_offering_payload(row: CityServiceOffering) -> dict:
    return {
        "id": row.id,
        "service_id": row.service_id,
        "service_name": row.service.service_name if row.service_id else "",
        "service_type": row.service.service_type if row.service_id else "",
        "govt_fee": _money(row.govt_fee),
        "service_fee": _money(row.service_fee) or "0.00",
        "processing_time": row.processing_time or "",
        "validity": row.validity or "",
        "is_popular": row.is_popular,
        "is_active": row.is_active,
        "display_order": row.display_order,
    }


def _admin_city_payload(city: City) -> dict:
    offerings = list(
        city.service_offerings.select_related("service").order_by("display_order", "id")
    )
    return {
        "id": city.id,
        "name": city.name,
        "slug": city.slug,
        "is_active": city.is_active,
        "display_order": city.display_order,
        "offerings": [_admin_city_offering_payload(o) for o in offerings],
    }


def _admin_offering_payload(row: CountryServiceOffering) -> dict:
    return {
        "id": row.id,
        "service_id": row.service_id,
        "service_name": row.service.service_name if row.service_id else "",
        "service_type": row.service.service_type if row.service_id else "",
        "govt_fee": _money(row.govt_fee),
        "service_fee": _money(row.service_fee) or "0.00",
        "processing_time": row.processing_time or "",
        "validity": row.validity or "",
        "is_popular": row.is_popular,
        "is_active": row.is_active,
        "display_order": row.display_order,
    }


def _admin_country_payload(country: Country) -> dict:
    cities = list(country.cities.all().order_by("display_order", "name"))
    offerings = list(
        country.service_offerings.select_related("service").order_by("display_order", "id")
    )
    return {
        "id": country.id,
        "name": country.name,
        "slug": country.slug,
        "currency_code": country.currency_code,
        "currency_symbol": country.currency_symbol,
        "is_active": country.is_active,
        "display_order": country.display_order,
        "cities": [_admin_city_payload(c) for c in cities],
        "offerings": [_admin_offering_payload(o) for o in offerings],
        "city_count": len(cities),
    }


def _parse_bool(value, default=True) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _parse_decimal(value):
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except Exception:
        return None


def _sync_cities(country: Country, cities_data) -> list[str]:
    errors: list[str] = []
    if cities_data is None:
        return errors
    if not isinstance(cities_data, list):
        return ["cities must be a list"]

    keep_ids: set[int] = set()
    for index, raw in enumerate(cities_data):
        if not isinstance(raw, dict):
            errors.append(f"cities[{index}] must be an object")
            continue
        name = str(raw.get("name") or "").strip()
        if not name:
            errors.append(f"cities[{index}].name is required")
            continue
        slug = str(raw.get("slug") or "").strip() or slugify(name)
        if not slug:
            errors.append(f"cities[{index}].slug is invalid")
            continue
        display_order = (index + 1) * 10
        is_active = _parse_bool(raw.get("is_active"), True)
        city_id = raw.get("id")
        city = None
        if city_id:
            city = City.objects.filter(id=city_id, country=country).first()
        if city is None:
            if City.objects.filter(slug=slug).exclude(country=country).exists():
                errors.append(f"City slug '{slug}' is already used")
                continue
            city = City(country=country)
        elif City.objects.filter(slug=slug).exclude(id=city.id).exists():
            errors.append(f"City slug '{slug}' is already used")
            continue
        city.name = name
        city.slug = slug
        city.display_order = display_order
        city.is_active = is_active
        city.save()
        keep_ids.add(city.id)

        if "offerings" in raw:
            city_errors = _sync_city_offerings(city, raw.get("offerings"))
            errors.extend(city_errors)

    if errors:
        return errors

    country.cities.exclude(id__in=keep_ids).delete()
    return errors


def _sync_city_offerings(city: City, offerings_data) -> list[str]:
    """Replace city fee overrides. Empty list clears overrides (inherit country)."""
    errors: list[str] = []
    if not isinstance(offerings_data, list):
        return [f"City '{city.slug}' offerings must be a list"]

    keep_ids: set[int] = set()
    for index, raw in enumerate(offerings_data):
        if not isinstance(raw, dict):
            errors.append(f"city offerings[{index}] must be an object")
            continue
        try:
            service_id = int(raw.get("service_id"))
        except (TypeError, ValueError):
            errors.append(f"city offerings[{index}].service_id is required")
            continue
        if not Service.objects.filter(id=service_id).exists():
            errors.append(f"city offerings[{index}].service_id is invalid")
            continue

        govt_fee = _parse_decimal(raw.get("govt_fee"))
        fee = _parse_decimal(raw.get("service_fee"))
        service_fee = fee if fee is not None else Decimal("0")
        processing_time = str(raw.get("processing_time") or "").strip()
        validity = str(raw.get("validity") or "").strip()
        is_popular = _parse_bool(raw.get("is_popular"), False)
        is_active = _parse_bool(raw.get("is_active"), True)
        display_order = (index + 1) * 10

        row, _created = CityServiceOffering.objects.get_or_create(
            city=city,
            service_id=service_id,
            defaults={
                "govt_fee": govt_fee,
                "service_fee": service_fee,
                "processing_time": processing_time,
                "validity": validity,
                "is_popular": is_popular,
                "is_active": is_active,
                "display_order": display_order,
            },
        )
        # Force exact admin values (avoid model.save() country prefill overwriting 0 fees).
        CityServiceOffering.objects.filter(pk=row.pk).update(
            govt_fee=govt_fee,
            service_fee=service_fee,
            processing_time=processing_time,
            validity=validity,
            is_popular=is_popular,
            is_active=is_active,
            display_order=display_order,
        )
        keep_ids.add(row.id)

    if errors:
        return errors

    city.service_offerings.exclude(id__in=keep_ids).delete()
    return errors


def _sync_offerings(country: Country, offerings_data) -> list[str]:
    errors: list[str] = []
    if offerings_data is None:
        return errors
    if not isinstance(offerings_data, list):
        return ["offerings must be a list"]

    keep_ids: set[int] = set()
    for index, raw in enumerate(offerings_data):
        if not isinstance(raw, dict):
            errors.append(f"offerings[{index}] must be an object")
            continue
        service_id = raw.get("service_id")
        try:
            service_id = int(service_id)
        except (TypeError, ValueError):
            errors.append(f"offerings[{index}].service_id is required")
            continue
        service = Service.objects.filter(id=service_id).first()
        if not service:
            errors.append(f"offerings[{index}].service_id is invalid")
            continue

        offering_id = raw.get("id")
        row = None
        if offering_id:
            row = CountryServiceOffering.objects.filter(id=offering_id, country=country).first()
        if row is None:
            row = CountryServiceOffering.objects.filter(country=country, service_id=service_id).first()
        if row is None:
            row = CountryServiceOffering(country=country, service=service)
        else:
            row.service = service

        row.govt_fee = _parse_decimal(raw.get("govt_fee"))
        fee = _parse_decimal(raw.get("service_fee"))
        row.service_fee = fee if fee is not None else Decimal("0")
        row.processing_time = str(raw.get("processing_time") or "").strip()
        row.validity = str(raw.get("validity") or "").strip()
        row.is_popular = _parse_bool(raw.get("is_popular"), False)
        row.is_active = _parse_bool(raw.get("is_active"), True)
        row.display_order = (index + 1) * 10
        row.save()
        keep_ids.add(row.id)

    if errors:
        return errors

    country.service_offerings.exclude(id__in=keep_ids).delete()
    return errors


def _apply_country_fields(country: Country, data: dict, *, creating: bool) -> list[str]:
    errors: list[str] = []
    if "name" in data or creating:
        name = str(data.get("name") or "").strip()
        if not name:
            errors.append("name is required")
        else:
            country.name = name
    if "slug" in data or creating:
        slug = str(data.get("slug") or "").strip() or slugify(country.name or "")
        if not slug:
            errors.append("slug is required")
        elif Country.objects.filter(slug=slug).exclude(pk=country.pk).exists():
            errors.append("slug must be unique")
        else:
            country.slug = slug
    if "currency_code" in data or creating:
        country.currency_code = str(data.get("currency_code") or "USD").strip()[:8] or "USD"
    if "currency_symbol" in data or creating:
        country.currency_symbol = str(data.get("currency_symbol") or "$").strip()[:8] or "$"
    if "is_active" in data or creating:
        country.is_active = _parse_bool(data.get("is_active"), True)
    if "display_order" in data:
        try:
            country.display_order = int(data.get("display_order") or 0)
        except (TypeError, ValueError):
            errors.append("display_order must be an integer")
    return errors


class AdminHubCountryListCreateAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_module = "hub_countries"

    def get(self, request):
        rows = Country.objects.prefetch_related("cities", "service_offerings__service").order_by(
            "display_order", "name"
        )
        return api_success(
            "Service hub countries fetched.",
            {"countries": [_admin_country_payload(row) for row in rows]},
        )

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        country = Country()
        errors = _apply_country_fields(country, data, creating=True)
        if errors:
            return api_error({"fields": errors}, error_code="VALIDATION_ERROR")
        if "display_order" not in data:
            from django.db.models import Max

            max_order = Country.objects.aggregate(m=Max("display_order")).get("m") or 0
            country.display_order = int(max_order) + 10
        with transaction.atomic():
            country.save()
            city_errors = _sync_cities(country, data.get("cities"))
            offering_errors = _sync_offerings(country, data.get("offerings"))
            if city_errors or offering_errors:
                transaction.set_rollback(True)
                return api_error(
                    {"fields": city_errors + offering_errors},
                    error_code="VALIDATION_ERROR",
                )
        country = Country.objects.prefetch_related("cities", "service_offerings__service").get(pk=country.pk)
        return api_success(
            "Service hub country created.",
            {"country": _admin_country_payload(country)},
            http_status=status.HTTP_201_CREATED,
        )


class AdminHubCountryReorderAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_module = "hub_countries"

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        ordered_ids = data.get("ordered_ids") or data.get("ids") or []
        if not isinstance(ordered_ids, list) or not ordered_ids:
            return api_error(
                {"ordered_ids": ["Provide an ordered list of country ids."]},
                error_code="VALIDATION_ERROR",
            )
        try:
            normalized_ids = [int(value) for value in ordered_ids]
        except (TypeError, ValueError):
            return api_error({"ordered_ids": ["Ids must be integers."]}, error_code="VALIDATION_ERROR")

        rows = {row.id: row for row in Country.objects.filter(id__in=normalized_ids)}
        if len(rows) != len(set(normalized_ids)):
            return api_error("One or more country ids are invalid.", error_code="VALIDATION_ERROR")

        for index, country_id in enumerate(normalized_ids, start=1):
            row = rows[country_id]
            next_order = index * 10
            if row.display_order != next_order:
                row.display_order = next_order
                row.save(update_fields=["display_order", "updated_at"])

        refreshed = list(
            Country.objects.prefetch_related("cities", "service_offerings__service").order_by(
                "display_order", "name"
            )
        )
        return api_success(
            "Service hub countries reordered.",
            {"countries": [_admin_country_payload(row) for row in refreshed]},
        )


class AdminHubCountryDetailAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_module = "hub_countries"

    def get(self, request, country_id: int):
        country = (
            Country.objects.prefetch_related("cities", "service_offerings__service")
            .filter(id=country_id)
            .first()
        )
        if not country:
            return api_error("Country not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        return api_success("Service hub country fetched.", {"country": _admin_country_payload(country)})

    def patch(self, request, country_id: int):
        country = Country.objects.filter(id=country_id).first()
        if not country:
            return api_error("Country not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        data = request.data if isinstance(request.data, dict) else {}
        errors = _apply_country_fields(country, data, creating=False)
        if errors:
            return api_error({"fields": errors}, error_code="VALIDATION_ERROR")
        with transaction.atomic():
            country.save()
            city_errors = _sync_cities(country, data.get("cities")) if "cities" in data else []
            offering_errors = _sync_offerings(country, data.get("offerings")) if "offerings" in data else []
            if city_errors or offering_errors:
                transaction.set_rollback(True)
                return api_error(
                    {"fields": city_errors + offering_errors},
                    error_code="VALIDATION_ERROR",
                )
        country = Country.objects.prefetch_related("cities", "service_offerings__service").get(pk=country.pk)
        return api_success("Service hub country updated.", {"country": _admin_country_payload(country)})

    def delete(self, request, country_id: int):
        country = Country.objects.filter(id=country_id).first()
        if not country:
            return api_error("Country not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        country.delete()
        return api_success("Service hub country deleted.", {})
