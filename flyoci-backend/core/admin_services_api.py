"""Admin console Service catalog CRUD (admin role only)."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from rest_framework import status
from rest_framework.views import APIView

from core.auth import StaffJWTAuthentication, StaffRolePermission
from core.fee_category_api import resolve_category, sync_service_total_from_default_plan
from core.models import Category, Country, CountryServiceOffering, FeePlan, Service
from core.serializers import ServiceSerializer
from core.views import api_error, api_success
from core.country_pricing import _money as _format_money

# service_type values wired into dedicated frontend/backend workflows.
# Changing these after create breaks routing (hrefs, case flows, public pricing maps).
CODE_KEYED_SERVICE_TYPES = frozenset(
    {
        "new_oci",
        "oci_renewal",
        "oci_update",
        "evisa_1year",
        "evisa_5year",
        "apostille",
        "passport_renewal",
        "document_audit",
    }
)

VALID_SERVICE_TYPES = {choice[0] for choice in Service.SERVICE_TYPE_CHOICES}


def _combo_component_ids(data, service_id=None):
    if "combo_component_ids" not in data:
        return []

    raw_ids = data.get("combo_component_ids")
    if not isinstance(raw_ids, list):
        raise ValueError("combo_component_ids must be an array.")

    try:
        component_ids = [int(value) for value in raw_ids]
    except (TypeError, ValueError) as exc:
        raise ValueError("combo_component_ids must contain numeric service IDs.") from exc

    if len(component_ids) != len(set(component_ids)):
        raise ValueError("combo_component_ids must not contain duplicates.")
    if service_id is not None and service_id in component_ids:
        raise ValueError("A combo service cannot include itself.")

    components = list(Service.objects.filter(id__in=component_ids))
    found_ids = {component.id for component in components}
    missing_ids = [value for value in component_ids if value not in found_ids]
    if missing_ids:
        raise ValueError(f"Invalid combo component service ID(s): {missing_ids}.")

    inactive = [component.service_name for component in components if not component.is_active]
    if inactive:
        raise ValueError(f"Combo components must be active: {', '.join(inactive)}.")

    nested = [component.service_name for component in components if component.service_type == "combo"]
    if nested:
        raise ValueError(f"Nested combo components are not allowed: {', '.join(nested)}.")

    return component_ids


def _to_decimal(value, field_name: str) -> Decimal:
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"Invalid {field_name}.") from exc


def _service_payload(service: Service) -> dict:
    data = ServiceSerializer(service).data
    data["code_keyed"] = service.service_type in CODE_KEYED_SERVICE_TYPES
    data["code_keyed_warning"] = (
        "service_type is used by OCI / e-visa / apostille / passport / audit code-keyed workflows. Changing it breaks routing."
        if service.service_type in CODE_KEYED_SERVICE_TYPES
        else ""
    )
    return data


class AdminServiceListCreateAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    # Services & Categories share one console page — either module grant is enough.
    required_modules = ["services", "categories"]

    def get(self, request):
        queryset = Service.objects.select_related("category").prefetch_related("fee_plans").order_by("service_name")

        search = (request.query_params.get("search") or "").strip()
        service_type = (request.query_params.get("service_type") or "").strip()
        category = (request.query_params.get("category") or "").strip()
        active = (request.query_params.get("active") or "").strip().lower()

        if search:
            queryset = queryset.filter(service_name__icontains=search)
        if service_type:
            queryset = queryset.filter(service_type=service_type)
        if category:
            if category.isdigit():
                queryset = queryset.filter(category_id=int(category))
            else:
                queryset = queryset.filter(category__slug=category)
        if active in {"1", "true", "yes"}:
            queryset = queryset.filter(is_active=True)
        elif active in {"0", "false", "no"}:
            queryset = queryset.filter(is_active=False)

        try:
            page = max(1, int(request.query_params.get("page") or 1))
        except (TypeError, ValueError):
            page = 1
        try:
            page_size = min(100, max(1, int(request.query_params.get("page_size") or 25)))
        except (TypeError, ValueError):
            page_size = 25

        total = queryset.count()
        start = (page - 1) * page_size
        end = start + page_size
        rows = list(queryset[start:end])

        categories = (
            Category.objects.filter(is_active=True)
            .exclude(slug="audit")
            .order_by("display_order", "name")
        )
        return api_success(
            "Services fetched successfully.",
            {
                "services": [_service_payload(row) for row in rows],
                "pagination": {
                    "page": page,
                    "page_size": page_size,
                    "total": total,
                    "total_pages": max(1, (total + page_size - 1) // page_size),
                },
                "meta": {
                    "service_types": [{"id": k, "label": v} for k, v in Service.SERVICE_TYPE_CHOICES],
                    "categories": [{"id": row.slug, "label": row.name, "category_id": row.id} for row in categories],
                    "code_keyed_types": sorted(CODE_KEYED_SERVICE_TYPES),
                },
            },
        )

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        service_name = str(data.get("service_name") or "").strip()
        service_type = str(data.get("service_type") or "").strip()
        category_raw = data.get("category")
        description = str(data.get("description") or "").strip()

        if not service_name:
            return api_error({"service_name": ["Service name is required."]}, error_code="VALIDATION_ERROR")
        if service_type not in VALID_SERVICE_TYPES:
            return api_error({"service_type": ["Invalid service type."]}, error_code="VALIDATION_ERROR")
        if Service.objects.filter(service_name__iexact=service_name).exists():
            return api_error({"service_name": ["A service with this name already exists."]}, error_code="VALIDATION_ERROR")

        try:
            combo_component_ids = _combo_component_ids(data)
        except ValueError as exc:
            return api_error(str(exc), error_code="VALIDATION_ERROR")
        if service_type != "combo" and combo_component_ids:
            return api_error("Only combo services may have combo components.", error_code="VALIDATION_ERROR")

        # Category is optional — empty/null is allowed (combos default to Combo category).
        category = resolve_category(category_raw) if category_raw not in (None, "") else (
            Category.objects.filter(slug="combo").first() if service_type == "combo" else None
        )
        if category_raw not in (None, "") and not category:
            return api_error({"category": ["Invalid category."]}, error_code="VALIDATION_ERROR")

        try:
            base_fee = _to_decimal(data.get("base_fee", 0), "base_fee")
            government_fee = _to_decimal(data.get("government_fee", 0), "government_fee")
            total_fee = data.get("total_fee", None)
            total_fee = _to_decimal(total_fee, "total_fee") if total_fee not in (None, "") else base_fee + government_fee
            audit_fee = _to_decimal(data.get("audit_fee", 15), "audit_fee")
        except ValueError as exc:
            return api_error(str(exc), error_code="VALIDATION_ERROR")

        processing_time_days = data.get("processing_time_days", None)
        if processing_time_days in ("", None):
            processing_time_days = None
        else:
            try:
                processing_time_days = int(processing_time_days)
            except (TypeError, ValueError):
                return api_error({"processing_time_days": ["Must be an integer."]}, error_code="VALIDATION_ERROR")

        is_active = bool(data.get("is_active", True))
        show_on_homepage = bool(data.get("show_on_homepage", False))

        service = Service.objects.create(
            service_name=service_name,
            description=description,
            base_fee=base_fee,
            government_fee=government_fee,
            total_fee=total_fee,
            audit_fee=audit_fee,
            service_type=service_type,
            category=category,
            processing_time_days=processing_time_days,
            is_active=is_active,
            show_on_homepage=show_on_homepage,
        )
        FeePlan.objects.create(
            service=service,
            plan_code="standard",
            label="Standard",
            fee=total_fee,
            is_default=True,
            is_active=True,
            display_order=1,
        )
        if service_type == "combo":
            service.combo_components.set(combo_component_ids)
        return api_success(
            "Service created successfully.",
            {"service": _service_payload(service)},
            http_status=status.HTTP_201_CREATED,
        )


class AdminServiceDetailAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_modules = ["services", "categories"]

    def get(self, request, service_id: int):
        service = Service.objects.filter(id=service_id).select_related("category").prefetch_related("fee_plans").first()
        if not service:
            return api_error("Service not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        return api_success("Service fetched successfully.", {"service": _service_payload(service)})

    def patch(self, request, service_id: int):
        service = Service.objects.filter(id=service_id).select_related("category").first()
        if not service:
            return api_error("Service not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        data = request.data if isinstance(request.data, dict) else {}
        updates = []
        combo_component_ids = None

        if "service_name" in data:
            name = str(data.get("service_name") or "").strip()
            if not name:
                return api_error({"service_name": ["Service name is required."]}, error_code="VALIDATION_ERROR")
            if Service.objects.filter(service_name__iexact=name).exclude(id=service.id).exists():
                return api_error({"service_name": ["A service with this name already exists."]}, error_code="VALIDATION_ERROR")
            service.service_name = name
            updates.append("service_name")

        if "description" in data:
            service.description = str(data.get("description") or "").strip()
            updates.append("description")

        if "service_type" in data:
            next_type = str(data.get("service_type") or "").strip()
            if next_type != service.service_type:
                if service.service_type in CODE_KEYED_SERVICE_TYPES:
                    return api_error(
                        {
                            "service_type": [
                                "This service_type is code-keyed (OCI / e-visa / apostille / passport / audit). Changing it breaks routing."
                            ]
                        },
                        error_code="VALIDATION_ERROR",
                    )
                if next_type not in VALID_SERVICE_TYPES:
                    return api_error({"service_type": ["Invalid service type."]}, error_code="VALIDATION_ERROR")
                if next_type in CODE_KEYED_SERVICE_TYPES:
                    return api_error(
                        {
                            "service_type": [
                                "Cannot reassign an existing service onto a code-keyed workflow type. Create a new row instead."
                            ]
                        },
                        error_code="VALIDATION_ERROR",
                    )
                service.service_type = next_type
                updates.append("service_type")

        if "combo_component_ids" in data:
            try:
                combo_component_ids = _combo_component_ids(data, service.id)
            except ValueError as exc:
                return api_error(str(exc), error_code="VALIDATION_ERROR")
            if service.service_type != "combo" and combo_component_ids:
                return api_error("Only combo services may have combo components.", error_code="VALIDATION_ERROR")
            updates.append("combo_components")

        if "category" in data:
            raw_category = data.get("category")
            if raw_category in (None, ""):
                service.category = None
                updates.append("category")
            else:
                category = resolve_category(raw_category)
                if not category:
                    return api_error({"category": ["Invalid category."]}, error_code="VALIDATION_ERROR")
                service.category = category
                updates.append("category")

        for field in ("base_fee", "government_fee", "total_fee", "audit_fee"):
            if field in data and data.get(field) not in (None, ""):
                try:
                    setattr(service, field, _to_decimal(data.get(field), field))
                except ValueError as exc:
                    return api_error(str(exc), error_code="VALIDATION_ERROR")
                updates.append(field)

        if "processing_time_days" in data:
            raw = data.get("processing_time_days")
            if raw in ("", None):
                service.processing_time_days = None
            else:
                try:
                    service.processing_time_days = int(raw)
                except (TypeError, ValueError):
                    return api_error({"processing_time_days": ["Must be an integer."]}, error_code="VALIDATION_ERROR")
            updates.append("processing_time_days")

        if "is_active" in data:
            service.is_active = bool(data.get("is_active"))
            updates.append("is_active")

        if "show_on_homepage" in data:
            service.show_on_homepage = bool(data.get("show_on_homepage"))
            updates.append("show_on_homepage")

        if not updates:
            return api_error("No fields to update.", error_code="VALIDATION_ERROR")

        service.save()
        if combo_component_ids is not None:
            service.combo_components.set(
                combo_component_ids if service.service_type == "combo" else []
            )
        if "total_fee" in updates:
            default_plan = service.fee_plans.filter(is_default=True).first() or service.fee_plans.order_by("id").first()
            if default_plan:
                default_plan.fee = service.total_fee
                default_plan.save(update_fields=["fee", "updated_at"])
            else:
                FeePlan.objects.create(
                    service=service,
                    plan_code="standard",
                    label="Standard",
                    fee=service.total_fee,
                    is_default=True,
                    is_active=True,
                    display_order=1,
                )
        return api_success("Service updated successfully.", {"service": _service_payload(service)})

    def delete(self, request, service_id: int):
        from django.db import transaction

        from core.models import Application

        service = Service.objects.filter(id=service_id).first()
        if not service:
            return api_error("Service not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        with transaction.atomic():
            application_count = Application.objects.filter(service_id=service.id).count()
            # Detach historical cases and combo purchases (service_type remains on the application row).
            Application.objects.filter(service_id=service.id).update(service_id=None)
            from core.models import ComboGroup
            ComboGroup.objects.filter(combo_service_id=service.id).update(combo_service_id=None)
            # Clear catalog links that may still PROTECT until migration CASCADE applies.
            service.country_offerings.all().delete()
            service.city_offerings.all().delete()
            service.origin_country_visa_options.all().delete()
            service.delete()
            return api_success(
                "Service deleted successfully.",
                {
                    "deleted": True,
                    "archived": False,
                    "application_count": application_count,
                },
            )


def _country_pricing_payload(row: CountryServiceOffering) -> dict:
    return {
        "id": row.id,
        "country_id": row.country_id,
        "country_name": row.country.name if row.country_id else "",
        "country_slug": row.country.slug if row.country_id else "",
        "service_id": row.service_id,
        "service_fee": _format_money(row.service_fee),
        "audit_fee": _format_money(row.audit_fee) if row.audit_fee is not None else None,
        "govt_fee": _format_money(row.govt_fee) if row.govt_fee is not None else None,
        "is_active": row.is_active,
        "display_order": row.display_order,
        "processing_time": row.processing_time or "",
        "validity": row.validity or "",
    }


class AdminServiceCountryPricingListCreateAPIView(APIView):
    """CRUD list/create for CountryServiceOffering rows tied to a catalog Service."""

    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_modules = ["services", "categories"]

    def get(self, request, service_id: int):
        service = Service.objects.filter(id=service_id).first()
        if not service:
            return api_error("Service not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        rows = (
            CountryServiceOffering.objects.filter(service=service)
            .select_related("country")
            .order_by("display_order", "country__name", "id")
        )
        countries = list(
            Country.objects.filter(is_active=True).order_by("display_order", "name").values("id", "name", "slug")
        )
        return api_success(
            "Country pricing loaded.",
            {
                "service_id": service.id,
                "base_fee": _format_money(service.total_fee or service.base_fee),
                "audit_fee": _format_money(service.audit_fee),
                "offerings": [_country_pricing_payload(row) for row in rows],
                "countries": list(countries),
            },
        )

    def post(self, request, service_id: int):
        from django.utils.text import slugify

        service = Service.objects.filter(id=service_id).first()
        if not service:
            return api_error("Service not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        data = request.data if isinstance(request.data, dict) else {}
        country_id = data.get("country_id")
        country_slug = str(data.get("country_slug") or "").strip().lower()
        new_country_name = str(data.get("new_country_name") or data.get("country_name") or "").strip()
        country = None

        if country_id not in (None, ""):
            try:
                country = Country.objects.filter(id=int(country_id)).first()
            except (TypeError, ValueError):
                country = None
        if country is None and country_slug:
            country = Country.objects.filter(slug=country_slug).first()

        # Create a hub country inline when name is provided and no existing country matched.
        if country is None and new_country_name:
            slug = country_slug or slugify(new_country_name)
            if not slug:
                return api_error("Could not build a country slug from the name.", error_code="VALIDATION_ERROR")
            existing = Country.objects.filter(slug=slug).first()
            if existing:
                country = existing
            else:
                from django.db.models import Max

                max_order = Country.objects.aggregate(m=Max("display_order")).get("m") or 0
                country = Country.objects.create(
                    name=new_country_name,
                    slug=slug,
                    currency_code=str(data.get("currency_code") or "GBP").strip()[:8] or "GBP",
                    currency_symbol=str(data.get("currency_symbol") or "£").strip()[:8] or "£",
                    is_active=True,
                    display_order=int(max_order) + 10,
                )

        if country is None:
            return api_error(
                "Select an existing country or enter a new country name.",
                error_code="VALIDATION_ERROR",
            )

        if CountryServiceOffering.objects.filter(service=service, country=country).exists():
            return api_error(
                "An override already exists for this country. Edit the existing row.",
                error_code="VALIDATION_ERROR",
            )

        try:
            service_fee = _to_decimal(data.get("service_fee", "0"), "service_fee")
        except ValueError as exc:
            return api_error(str(exc), error_code="VALIDATION_ERROR")

        audit_fee = None
        if "audit_fee" in data and data.get("audit_fee") not in (None, ""):
            try:
                audit_fee = _to_decimal(data.get("audit_fee"), "audit_fee")
            except ValueError as exc:
                return api_error(str(exc), error_code="VALIDATION_ERROR")

        row = CountryServiceOffering.objects.create(
            country=country,
            service=service,
            service_fee=service_fee,
            audit_fee=audit_fee,
            is_active=bool(data.get("is_active", True)),
            display_order=int(data.get("display_order") or 0),
            processing_time=str(data.get("processing_time") or "").strip(),
            validity=str(data.get("validity") or "").strip(),
        )
        return api_success(
            "Country pricing created.",
            {"offering": _country_pricing_payload(row)},
            http_status=status.HTTP_201_CREATED,
        )


class AdminServiceCountryPricingDetailAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_modules = ["services", "categories"]

    def patch(self, request, service_id: int, offering_id: int):
        row = (
            CountryServiceOffering.objects.filter(id=offering_id, service_id=service_id)
            .select_related("country", "service")
            .first()
        )
        if not row:
            return api_error("Country pricing not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        data = request.data if isinstance(request.data, dict) else {}
        updates: list[str] = []

        if "service_fee" in data:
            try:
                row.service_fee = _to_decimal(data.get("service_fee"), "service_fee")
            except ValueError as exc:
                return api_error(str(exc), error_code="VALIDATION_ERROR")
            updates.append("service_fee")

        if "audit_fee" in data:
            raw = data.get("audit_fee")
            if raw in (None, ""):
                row.audit_fee = None
            else:
                try:
                    row.audit_fee = _to_decimal(raw, "audit_fee")
                except ValueError as exc:
                    return api_error(str(exc), error_code="VALIDATION_ERROR")
            updates.append("audit_fee")

        if "is_active" in data:
            row.is_active = bool(data.get("is_active"))
            updates.append("is_active")

        if "display_order" in data:
            try:
                row.display_order = int(data.get("display_order") or 0)
            except (TypeError, ValueError):
                return api_error("Invalid display_order.", error_code="VALIDATION_ERROR")
            updates.append("display_order")

        if "processing_time" in data:
            row.processing_time = str(data.get("processing_time") or "").strip()
            updates.append("processing_time")

        if "validity" in data:
            row.validity = str(data.get("validity") or "").strip()
            updates.append("validity")

        if not updates:
            return api_error("No fields to update.", error_code="VALIDATION_ERROR")

        updates.append("updated_at")
        row.save(update_fields=updates)
        return api_success("Country pricing updated.", {"offering": _country_pricing_payload(row)})

    def delete(self, request, service_id: int, offering_id: int):
        row = CountryServiceOffering.objects.filter(id=offering_id, service_id=service_id).first()
        if not row:
            return api_error("Country pricing not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        row.delete()
        return api_success("Country pricing deleted.", {"deleted": True})

