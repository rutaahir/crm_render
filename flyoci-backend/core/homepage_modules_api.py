"""Public + admin APIs for ordered homepage sections."""

from __future__ import annotations

from django.db import transaction
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.views import APIView

from core.auth import StaffJWTAuthentication, StaffRolePermission
from core.models import HomepageModule, HomepageSettings
from core.views import api_error, api_success

# Stable catalog of homepage sections. Order here is the default seed order.
DEFAULT_HOMEPAGE_MODULES = [
    {"key": "hero", "label": "Hero"},
    {"key": "what_we_do", "label": "What We Do"},
    {"key": "category_services", "label": "Category Services"},
    {"key": "origin_countries", "label": "Origin Countries"},
    {"key": "document_audit", "label": "Assessment Promo"},
    {"key": "how_it_works", "label": "How It Works"},
    {"key": "pricing", "label": "Pricing"},
    {"key": "trust_features", "label": "Trust Features"},
    {"key": "testimonials", "label": "Testimonials"},
    {"key": "blog", "label": "Blog"},
    {"key": "final_cta", "label": "Final CTA"},
]


def _parse_bool(raw, default: bool = False) -> bool:
    if raw is None or raw == "":
        return default
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def homepage_module_payload(row: HomepageModule) -> dict:
    return {
        "id": row.id,
        "key": row.key,
        "label": row.label,
        "display_order": row.display_order,
        "is_active": row.is_active,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def ensure_homepage_modules_seeded() -> list[HomepageModule]:
    """Insert any missing default modules; keep existing order/active flags."""
    existing = {row.key: row for row in HomepageModule.objects.all()}
    max_order = max((row.display_order for row in existing.values()), default=0)
    created = []
    for index, item in enumerate(DEFAULT_HOMEPAGE_MODULES, start=1):
        key = item["key"]
        if key in existing:
            row = existing[key]
            if row.label != item["label"]:
                row.label = item["label"]
                row.save(update_fields=["label", "updated_at"])
            continue
        max_order = max(max_order + 10, index * 10)
        created.append(
            HomepageModule(
                key=key,
                label=item["label"],
                display_order=max_order,
                is_active=True,
            )
        )
    if created:
        HomepageModule.objects.bulk_create(created)
    return list(HomepageModule.objects.order_by("display_order", "id"))


class PublicHomepageModulesAPIView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        ensure_homepage_modules_seeded()
        rows = HomepageModule.objects.filter(is_active=True).order_by("display_order", "id")
        return api_success(
            "Homepage modules loaded.",
            {"modules": [homepage_module_payload(row) for row in rows]},
        )


class AdminHomepageModuleListAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_module = "homepage"

    def get(self, request):
        rows = ensure_homepage_modules_seeded()
        return api_success(
            "Homepage modules loaded.",
            {"modules": [homepage_module_payload(row) for row in rows]},
        )


class AdminHomepageModuleReorderAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_module = "homepage"

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        ordered_ids = data.get("ordered_ids") or data.get("ids") or []
        if not isinstance(ordered_ids, list) or not ordered_ids:
            return api_error(
                {"ordered_ids": ["Provide an ordered list of module ids."]},
                error_code="VALIDATION_ERROR",
            )

        try:
            normalized_ids = [int(value) for value in ordered_ids]
        except (TypeError, ValueError):
            return api_error(
                {"ordered_ids": ["Ids must be integers."]},
                error_code="VALIDATION_ERROR",
            )

        ensure_homepage_modules_seeded()
        rows = {
            row.id: row
            for row in HomepageModule.objects.filter(id__in=normalized_ids)
        }
        if len(rows) != len(set(normalized_ids)):
            return api_error("One or more module ids are invalid.", error_code="VALIDATION_ERROR")

        with transaction.atomic():
            for index, module_id in enumerate(normalized_ids, start=1):
                row = rows[module_id]
                next_order = index * 10
                if row.display_order != next_order:
                    row.display_order = next_order
                    row.save(update_fields=["display_order", "updated_at"])

        refreshed = list(HomepageModule.objects.order_by("display_order", "id"))
        return api_success(
            "Homepage modules reordered successfully.",
            {"modules": [homepage_module_payload(row) for row in refreshed]},
        )


def homepage_settings_payload(row: HomepageSettings) -> dict:
    return {
        "pricing_preview_count": int(row.pricing_preview_count or 6),
        "pricing_title": (row.pricing_title or "").strip() or "Our services & fees",
        "pricing_subtitle": (row.pricing_subtitle or "").strip()
        or "Transparent pricing, clearly separated from government fees where they apply.",
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def ensure_homepage_settings() -> HomepageSettings:
    row, _ = HomepageSettings.objects.get_or_create(
        id=1,
        defaults={
            "pricing_preview_count": 6,
            "pricing_title": "Our services & fees",
            "pricing_subtitle": "Transparent pricing, clearly separated from government fees where they apply.",
        },
    )
    return row


class PublicHomepageSettingsAPIView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        row = ensure_homepage_settings()
        return api_success("Homepage settings loaded.", {"settings": homepage_settings_payload(row)})


class AdminHomepageSettingsAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_module = "homepage"

    def get(self, request):
        row = ensure_homepage_settings()
        return api_success("Homepage settings loaded.", {"settings": homepage_settings_payload(row)})

    def patch(self, request):
        row = ensure_homepage_settings()
        data = request.data if isinstance(request.data, dict) else {}
        update_fields = ["updated_at"]

        if "pricing_preview_count" in data and data.get("pricing_preview_count") is not None:
            try:
                count = int(data.get("pricing_preview_count"))
            except (TypeError, ValueError):
                return api_error(
                    {"pricing_preview_count": ["Must be an integer between 1 and 24."]},
                    error_code="VALIDATION_ERROR",
                )
            if count < 1 or count > 24:
                return api_error(
                    {"pricing_preview_count": ["Must be an integer between 1 and 24."]},
                    error_code="VALIDATION_ERROR",
                )
            row.pricing_preview_count = count
            update_fields.append("pricing_preview_count")

        if "pricing_title" in data:
            title = str(data.get("pricing_title") or "").strip()
            row.pricing_title = (title or "Our services & fees")[:160]
            update_fields.append("pricing_title")

        if "pricing_subtitle" in data:
            subtitle = str(data.get("pricing_subtitle") or "").strip()
            row.pricing_subtitle = (
                subtitle
                or "Transparent pricing, clearly separated from government fees where they apply."
            )[:320]
            update_fields.append("pricing_subtitle")

        row.save(update_fields=list(dict.fromkeys(update_fields)))
        return api_success(
            "Homepage settings updated.",
            {"settings": homepage_settings_payload(row)},
        )


class AdminHomepageModuleDetailAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_module = "homepage"

    def patch(self, request, module_id: int):
        row = HomepageModule.objects.filter(id=module_id).first()
        if not row:
            return api_error(
                "Homepage module not found.",
                error_code="NOT_FOUND",
                http_status=status.HTTP_404_NOT_FOUND,
            )

        data = request.data if isinstance(request.data, dict) else {}
        update_fields = ["updated_at"]

        if "label" in data:
            label = str(data.get("label") or "").strip()
            if not label:
                return api_error({"label": ["Label is required."]}, error_code="VALIDATION_ERROR")
            row.label = label[:120]
            update_fields.append("label")

        if "is_active" in data:
            row.is_active = _parse_bool(data.get("is_active"), row.is_active)
            update_fields.append("is_active")

        if "display_order" in data and data.get("display_order") is not None:
            try:
                row.display_order = max(0, int(data.get("display_order")))
            except (TypeError, ValueError):
                return api_error(
                    {"display_order": ["Must be an integer."]},
                    error_code="VALIDATION_ERROR",
                )
            update_fields.append("display_order")

        row.save(update_fields=list(dict.fromkeys(update_fields)))
        return api_success(
            "Homepage module updated.",
            {"module": homepage_module_payload(row)},
        )
