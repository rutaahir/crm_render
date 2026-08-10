"""Public + admin APIs for homepage origin-country cards and country landing pages."""

from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode

from django.db import transaction
from django.utils.text import slugify
from rest_framework import status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.views import APIView

from core.auth import StaffJWTAuthentication, StaffRolePermission
from core.country_pricing import resolve_service_fee_major
from core.models import OriginCountry, OriginCountryVisaOption, Service
from core.views import api_error, api_success


SERVICE_HREF_MAP = {
    "new_oci": "/services/new-oci",
    "oci_renewal": "/services/oci-renewal",
    "oci_update": "/services/oci-update",
    "apostille": "/apostille-services",
    "evisa_1year": "/indian-e-visa",
    "evisa_5year": "/indian-e-visa",
    "passport_renewal": "/services/passport-renewal",
    "document_audit": "/dashboard/start",
}

ORIGIN_OPTION_PLAN_PREFIX = "origin_opt_"


def _abs_media(request, field) -> str:
    if not field:
        return ""
    try:
        url = field.url
    except ValueError:
        return ""
    if request:
        return request.build_absolute_uri(url)
    return url


def _image_url(request, row: OriginCountry) -> str:
    media = _abs_media(request, row.image)
    if media:
        return media
    return (row.image_url or "").strip()


def _country_page_href(row: OriginCountry) -> str:
    slug = (row.slug or "").strip()
    if slug:
        return f"/visa/india/{slug}"
    return "/indian-e-visa"


def _resolve_cta_href(row: OriginCountry) -> str:
    if row.service_id and getattr(row, "service", None):
        mapped = SERVICE_HREF_MAP.get(row.service.service_type)
        if mapped:
            return mapped
    return (row.href or "/indian-e-visa").strip() or "/indian-e-visa"


def _resolve_service_label(row: OriginCountry) -> str:
    label = (row.service_label or "").strip()
    if label:
        return label
    if row.service_id and getattr(row, "service", None):
        return row.service.service_name
    return "Indian e-Visa"


def _duration_for_service_type(service_type: str) -> str:
    key = (service_type or "").strip().lower()
    if key == "evisa_5year":
        return "5-Year"
    return "1-Year"


def _option_cta_href(row: OriginCountry, option: OriginCountryVisaOption) -> str:
    from core.country_pricing import slugify_loose

    params = {
        "origin": (row.slug or "").strip(),
        "option": str(option.id),
        "duration": _duration_for_service_type(option.service.service_type if option.service_id else ""),
        # So start-order / checkout lock Applying From pricing to this nationality page.
        "country": slugify_loose((row.name or "").strip() or (row.slug or "").strip()),
    }
    return f"/indian-e-visa?{urlencode({k: v for k, v in params.items() if v})}"


def visa_option_payload(row: OriginCountry, option: OriginCountryVisaOption, *, admin: bool = False) -> dict:
    service = option.service if option.service_id else None
    # Public pages claim "prices for {country}" — resolve from Service country prices
    # (CountryServiceOffering). Admin still edits/stores the option.fee fallback.
    fee_value = option.fee
    fee_source = "option"
    if not admin and service is not None:
        # Prefer display name ("Canada") so hub slug "canada" matches; slug is often
        # "canadian-citizens" which is not a pricing country slug.
        amount, fee_source = resolve_service_fee_major(
            service,
            (row.name or "").strip() or (row.slug or "").strip(),
        )
        fee_value = amount
    data = {
        "id": option.id,
        "service_id": option.service_id,
        "service_type": service.service_type if service else "",
        "service_name": service.service_name if service else "",
        "label": option.label,
        "fee": str(fee_value),
        "fee_source": fee_source,
        "entries": (option.entries or "").strip(),
        "max_stay": (option.max_stay or "").strip(),
        "validity": (option.validity or "").strip(),
        "travel_purpose": (option.travel_purpose or "").strip(),
        "display_order": option.display_order,
        "is_active": option.is_active,
        "cta_href": _option_cta_href(row, option),
        "duration": _duration_for_service_type(service.service_type if service else ""),
    }
    if admin:
        data["plan_code"] = f"{ORIGIN_OPTION_PLAN_PREFIX}{option.id}"
        # Keep editable stored fee distinct from live resolved fee for transparency.
        data["stored_fee"] = str(option.fee)
        data["resolved_fee"] = str(
            resolve_service_fee_major(
                service,
                (row.name or "").strip() or (row.slug or "").strip(),
            )[0]
            if service is not None
            else option.fee
        )
    return data


def _visa_options_qs(row: OriginCountry, *, active_only: bool = False):
    qs = row.visa_options.select_related("service").order_by("display_order", "id")
    if active_only:
        qs = qs.filter(is_active=True)
    return qs


def _parse_bool(raw, default: bool = False) -> bool:
    if raw is None or raw == "":
        return default
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def _parse_faqs(raw) -> list[dict]:
    if raw is None or raw == "":
        return []
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError("faqs must be valid JSON.") from exc
    if not isinstance(raw, list):
        raise ValueError("faqs must be a list.")
    cleaned = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        q = str(item.get("question") or "").strip()
        a = str(item.get("answer") or "").strip()
        if q and a:
            cleaned.append({"question": q, "answer": a})
    return cleaned


def _parse_decimal(raw, *, field_name: str = "fee") -> Decimal:
    try:
        value = Decimal(str(raw).strip())
    except (InvalidOperation, AttributeError, TypeError) as exc:
        raise ValueError(f"{field_name} must be a valid number.") from exc
    if value < 0:
        raise ValueError(f"{field_name} must be zero or greater.")
    return value.quantize(Decimal("0.01"))


def _parse_visa_options(raw) -> list[dict]:
    if raw is None or raw == "":
        return []
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError("visa_options must be valid JSON.") from exc
    if not isinstance(raw, list):
        raise ValueError("visa_options must be a list.")

    cleaned: list[dict] = []
    seen_services: set[int] = set()
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        try:
            service_id = int(item.get("service_id"))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"visa_options[{index}].service_id must be an integer.") from exc
        if service_id in seen_services:
            raise ValueError("Each e-Visa service can only appear once per country.")
        service = Service.objects.filter(id=service_id).first()
        if not service:
            raise ValueError(f"visa_options[{index}]: service not found.")
        if not str(service.service_type or "").startswith("evisa"):
            raise ValueError(f"visa_options[{index}]: service must be an e-Visa catalog service.")

        label = str(item.get("label") or service.service_name or "").strip()[:160]
        if not label:
            raise ValueError(f"visa_options[{index}].label is required.")

        fee = _parse_decimal(item.get("fee"), field_name=f"visa_options[{index}].fee")
        try:
            display_order = int(item.get("display_order", (index + 1) * 10))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"visa_options[{index}].display_order must be an integer.") from exc

        cleaned.append(
            {
                "service_id": service_id,
                "label": label,
                "fee": fee,
                "entries": str(item.get("entries") or "").strip()[:64],
                "max_stay": str(item.get("max_stay") or "").strip()[:64],
                "validity": str(item.get("validity") or "").strip()[:64],
                "travel_purpose": str(item.get("travel_purpose") or "Tourism").strip()[:64] or "Tourism",
                "display_order": display_order,
                "is_active": _parse_bool(item.get("is_active"), True),
            }
        )
        seen_services.add(service_id)
    return cleaned


def _sync_visa_options(row: OriginCountry, options: list[dict]) -> None:
    keep_ids: list[int] = []
    for item in options:
        existing = OriginCountryVisaOption.objects.filter(
            origin_country=row,
            service_id=item["service_id"],
        ).first()
        if existing:
            for key, value in item.items():
                setattr(existing, key, value)
            existing.save()
            keep_ids.append(existing.id)
        else:
            created = OriginCountryVisaOption.objects.create(origin_country=row, **item)
            keep_ids.append(created.id)
    OriginCountryVisaOption.objects.filter(origin_country=row).exclude(id__in=keep_ids).delete()


def origin_country_payload(row: OriginCountry, request=None, *, admin: bool = False, detail: bool = False) -> dict:
    data = {
        "id": row.id,
        "country_code": row.country_code,
        "name": row.name,
        "slug": (row.slug or "").strip(),
        "destination_code": row.destination_code or "IN",
        "badge": f"{row.country_code} — {row.destination_code or 'IN'}",
        "service_label": _resolve_service_label(row),
        "href": _country_page_href(row),
        "cta_href": _resolve_cta_href(row),
        "secondary_label": (row.secondary_label or "").strip(),
        "secondary_href": (row.secondary_href or "").strip(),
        "image_url": _image_url(request, row),
        "page_title": (row.page_title or "").strip() or f"Indian Visa for {row.name}",
        "page_subtitle": (row.page_subtitle or "").strip(),
        "service_id": row.service_id,
        "display_order": row.display_order,
        "is_active": row.is_active,
    }
    if detail or admin:
        data["faqs"] = row.faqs if isinstance(row.faqs, list) else []
        options = _visa_options_qs(row, active_only=not admin)
        data["visa_options"] = [visa_option_payload(row, opt, admin=admin) for opt in options]
    if admin:
        data["service_name"] = row.service.service_name if row.service_id and row.service else ""
        data["stored_href"] = row.href or ""
        data["has_uploaded_image"] = bool(row.image)
        data["created_at"] = row.created_at
        data["updated_at"] = row.updated_at
    return data


def _parse_service_id(raw):
    if raw in (None, "", "null"):
        return None
    try:
        service_id = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("service_id must be an integer.") from exc
    if not Service.objects.filter(id=service_id).exists():
        raise ValueError("Linked service not found.")
    return service_id


def _unique_slug(base: str, exclude_id: int | None = None) -> str:
    slug = slugify(base)[:160] or "country"
    candidate = slug
    i = 2
    while True:
        qs = OriginCountry.objects.filter(slug=candidate)
        if exclude_id:
            qs = qs.exclude(id=exclude_id)
        if not qs.exists():
            return candidate
        candidate = f"{slug}-{i}"[:160]
        i += 1


def _apply_origin_country_fields(
    row: OriginCountry,
    data,
    *,
    creating: bool = False,
    files=None,
) -> tuple[list[str], list[dict] | None]:
    errors: list[str] = []
    files = files or {}
    visa_options: list[dict] | None = None

    if "country_code" in data or creating:
        code = str(data.get("country_code") or "").strip().upper()[:8]
        if not code:
            errors.append("country_code is required.")
        else:
            row.country_code = code

    if "name" in data or creating:
        name = str(data.get("name") or "").strip()
        if not name:
            errors.append("name is required.")
        else:
            row.name = name[:120]

    if "slug" in data or creating:
        raw_slug = str(data.get("slug") or "").strip()
        if not raw_slug:
            raw_slug = row.name or row.country_code or "country"
        row.slug = _unique_slug(raw_slug, exclude_id=None if creating else row.id)

    if "destination_code" in data or creating:
        dest = str(data.get("destination_code") or "IN").strip().upper()[:8] or "IN"
        row.destination_code = dest

    if "service_label" in data or creating:
        row.service_label = str(data.get("service_label") or "Indian e-Visa").strip()[:120] or "Indian e-Visa"

    if "href" in data or creating:
        row.href = str(data.get("href") or "/indian-e-visa").strip()[:255] or "/indian-e-visa"

    if "secondary_label" in data:
        row.secondary_label = str(data.get("secondary_label") or "").strip()[:120]
    elif creating:
        row.secondary_label = ""

    if "secondary_href" in data:
        row.secondary_href = str(data.get("secondary_href") or "").strip()[:255]
    elif creating:
        row.secondary_href = ""

    if "page_title" in data or creating:
        title = str(data.get("page_title") or "").strip()
        if not title and row.name:
            title = f"Indian Visa for {row.name}"
        row.page_title = title[:255]

    if "page_subtitle" in data or creating:
        row.page_subtitle = str(data.get("page_subtitle") or "").strip()

    if "faqs" in data:
        try:
            row.faqs = _parse_faqs(data.get("faqs"))
        except ValueError as exc:
            errors.append(str(exc))
    elif creating:
        row.faqs = []

    if "visa_options" in data:
        try:
            visa_options = _parse_visa_options(data.get("visa_options"))
        except ValueError as exc:
            errors.append(str(exc))
    elif creating:
        visa_options = []

    if "service_id" in data or creating:
        try:
            row.service_id = _parse_service_id(data.get("service_id"))
        except ValueError as exc:
            errors.append(str(exc))

    if "display_order" in data:
        try:
            row.display_order = int(data.get("display_order"))
        except (TypeError, ValueError):
            errors.append("display_order must be an integer.")
    elif creating:
        max_order = (
            OriginCountry.objects.order_by("-display_order").values_list("display_order", flat=True).first()
        )
        row.display_order = int(max_order or 0) + 10

    if "is_active" in data:
        row.is_active = _parse_bool(data.get("is_active"), row.is_active if not creating else True)
    elif creating:
        row.is_active = True

    if files.get("image"):
        if row.image:
            row.image.delete(save=False)
        row.image = files["image"]
    elif _parse_bool(data.get("clear_image"), False) and row.image:
        row.image.delete(save=False)
        row.image = None

    return errors, visa_options


def _save_country_with_options(row: OriginCountry, visa_options: list[dict] | None) -> OriginCountry:
    with transaction.atomic():
        row.save()
        if visa_options is not None:
            _sync_visa_options(row, visa_options)
    return OriginCountry.objects.select_related("service").prefetch_related("visa_options__service").get(id=row.id)


class PublicOriginCountriesAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        rows = (
            OriginCountry.objects.filter(is_active=True)
            .select_related("service")
            .order_by("display_order", "name")
        )
        return api_success(
            "Origin countries fetched successfully.",
            {
                "title": "Apply for an Indian Visa from These Countries",
                "subtitle": "Apply for Indian visas from the USA, UK, Canada, Australia, and other countries with FlyOCI.",
                "countries": [origin_country_payload(row, request) for row in rows],
            },
        )


class PublicOriginCountryDetailAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request, slug: str):
        slug = (slug or "").strip()
        row = (
            OriginCountry.objects.filter(is_active=True, slug=slug)
            .select_related("service")
            .prefetch_related("visa_options__service")
            .first()
        )
        if not row:
            return api_error("Origin country not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        siblings = (
            OriginCountry.objects.filter(is_active=True)
            .exclude(id=row.id)
            .select_related("service")
            .order_by("display_order", "name")
        )
        return api_success(
            "Origin country fetched successfully.",
            {
                "country": origin_country_payload(row, request, detail=True),
                "other_countries": [origin_country_payload(item, request) for item in siblings],
            },
        )


class AdminOriginCountryListCreateAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_module = "origin_countries"
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def get(self, request):
        rows = (
            OriginCountry.objects.select_related("service")
            .prefetch_related("visa_options__service")
            .order_by("display_order", "name")
        )
        return api_success(
            "Origin countries fetched successfully.",
            {"countries": [origin_country_payload(row, request, admin=True) for row in rows]},
        )

    def post(self, request):
        data = request.data
        row = OriginCountry()
        errors, visa_options = _apply_origin_country_fields(row, data, creating=True, files=request.FILES)
        if errors:
            return api_error({"fields": errors}, error_code="VALIDATION_ERROR")
        row = _save_country_with_options(row, visa_options)
        return api_success(
            "Origin country created successfully.",
            {"country": origin_country_payload(row, request, admin=True)},
            http_status=status.HTTP_201_CREATED,
        )


class AdminOriginCountryReorderAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_module = "origin_countries"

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

        rows = {
            row.id: row
            for row in OriginCountry.objects.filter(id__in=normalized_ids).select_related("service")
        }
        if len(rows) != len(set(normalized_ids)):
            return api_error("One or more country ids are invalid.", error_code="VALIDATION_ERROR")

        for index, country_id in enumerate(normalized_ids, start=1):
            row = rows[country_id]
            next_order = index * 10
            if row.display_order != next_order:
                row.display_order = next_order
                row.save(update_fields=["display_order", "updated_at"])

        refreshed = list(
            OriginCountry.objects.select_related("service")
            .prefetch_related("visa_options__service")
            .order_by("display_order", "name")
        )
        return api_success(
            "Origin countries reordered successfully.",
            {"countries": [origin_country_payload(row, request, admin=True) for row in refreshed]},
        )


class AdminOriginCountryDetailAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_module = "origin_countries"
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def get(self, request, country_id: int):
        row = (
            OriginCountry.objects.select_related("service")
            .prefetch_related("visa_options__service")
            .filter(id=country_id)
            .first()
        )
        if not row:
            return api_error("Origin country not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        return api_success(
            "Origin country fetched successfully.",
            {"country": origin_country_payload(row, request, admin=True)},
        )

    def patch(self, request, country_id: int):
        row = OriginCountry.objects.select_related("service").filter(id=country_id).first()
        if not row:
            return api_error("Origin country not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        errors, visa_options = _apply_origin_country_fields(row, request.data, creating=False, files=request.FILES)
        if errors:
            return api_error({"fields": errors}, error_code="VALIDATION_ERROR")
        row = _save_country_with_options(row, visa_options)
        return api_success(
            "Origin country updated successfully.",
            {"country": origin_country_payload(row, request, admin=True)},
        )

    def delete(self, request, country_id: int):
        row = OriginCountry.objects.filter(id=country_id).first()
        if not row:
            return api_error("Origin country not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        if row.image:
            row.image.delete(save=False)
        row.delete()
        return api_success("Origin country deleted successfully.", {})
