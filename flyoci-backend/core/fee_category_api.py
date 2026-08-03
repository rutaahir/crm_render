"""Category CRUD + FeePlan nested admin APIs + helpers."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from django.db import transaction
from rest_framework import status
from rest_framework.views import APIView

from core.auth import StaffJWTAuthentication, StaffRolePermission
from core.models import Category, FeePlan, Service
from core.views import api_error, api_success


def _to_decimal(value, field_name: str) -> Decimal:
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"Invalid {field_name}.") from exc


def category_payload(row: Category) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "slug": row.slug,
        "display_order": row.display_order,
        "is_active": row.is_active,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def fee_plan_payload(row: FeePlan) -> dict:
    return {
        "id": row.id,
        "service_id": row.service_id,
        "plan_code": row.plan_code,
        "label": row.label,
        "fee": row.fee,
        "is_default": row.is_default,
        "is_active": row.is_active,
        "display_order": row.display_order,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def resolve_category(raw) -> Category | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, Category):
        return raw
    if isinstance(raw, int) or (isinstance(raw, str) and raw.isdigit()):
        return Category.objects.filter(id=int(raw)).first()
    slug = str(raw).strip().lower()
    return Category.objects.filter(slug=slug).first()


def resolve_fee_plan(service: Service, plan_code: str | None = None) -> FeePlan | None:
    if not service:
        return None
    code = (plan_code or "").strip()
    if code:
        plan = service.fee_plans.filter(plan_code=code, is_active=True).first()
        if plan:
            return plan
    plan = service.fee_plans.filter(is_active=True, is_default=True).order_by("display_order", "id").first()
    if plan:
        return plan
    return service.fee_plans.filter(is_active=True).order_by("display_order", "id").first()


def sync_service_total_from_default_plan(service: Service) -> None:
    plan = resolve_fee_plan(service)
    if not plan:
        return
    if service.total_fee != plan.fee:
        service.total_fee = plan.fee
        service.save(update_fields=["total_fee", "updated_at"])


class AdminCategoryListCreateAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_modules = ["services", "categories"]

    def get(self, request):
        # Assessment is a service flow, not a browsable catalog category.
        rows = (
            Category.objects.exclude(slug="audit")
            .all()
            .order_by("display_order", "name")
        )
        return api_success("Categories fetched successfully.", {"categories": [category_payload(r) for r in rows]})

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        name = str(data.get("name") or "").strip()
        slug = str(data.get("slug") or name).strip().lower().replace(" ", "-")[:64]
        if not name:
            return api_error({"name": ["Name is required."]}, error_code="VALIDATION_ERROR")
        if not slug:
            return api_error({"slug": ["Slug is required."]}, error_code="VALIDATION_ERROR")
        if slug == "audit":
            return api_error(
                {"slug": ["Assessment is not a category. Create it as a service instead."]},
                error_code="VALIDATION_ERROR",
            )
        if Category.objects.filter(slug=slug).exists():
            return api_error({"slug": ["Slug already exists."]}, error_code="VALIDATION_ERROR")
        try:
            if data.get("display_order") not in (None, ""):
                display_order = int(data.get("display_order"))
            else:
                max_order = (
                    Category.objects.exclude(slug="audit")
                    .order_by("-display_order")
                    .values_list("display_order", flat=True)
                    .first()
                )
                display_order = int(max_order or 0) + 10
        except (TypeError, ValueError):
            return api_error({"display_order": ["Must be an integer."]}, error_code="VALIDATION_ERROR")
        row = Category.objects.create(
            name=name,
            slug=slug,
            display_order=display_order,
            is_active=bool(data.get("is_active", True)),
        )
        return api_success("Category created successfully.", {"category": category_payload(row)}, http_status=status.HTTP_201_CREATED)


class AdminCategoryReorderAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_modules = ["services", "categories"]

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        ordered_ids = data.get("ordered_ids") or data.get("ids") or []
        if not isinstance(ordered_ids, list) or not ordered_ids:
            return api_error({"ordered_ids": ["Provide an ordered list of category ids."]}, error_code="VALIDATION_ERROR")

        try:
            normalized_ids = [int(value) for value in ordered_ids]
        except (TypeError, ValueError):
            return api_error({"ordered_ids": ["Ids must be integers."]}, error_code="VALIDATION_ERROR")

        rows = {
            row.id: row
            for row in Category.objects.exclude(slug="audit").filter(id__in=normalized_ids)
        }
        if len(rows) != len(set(normalized_ids)):
            return api_error("One or more category ids are invalid.", error_code="VALIDATION_ERROR")

        # Space orders by 10 so future inserts can land between if needed.
        for index, category_id in enumerate(normalized_ids, start=1):
            row = rows[category_id]
            next_order = index * 10
            if row.display_order != next_order:
                row.display_order = next_order
                row.save(update_fields=["display_order", "updated_at"])

        refreshed = list(
            Category.objects.exclude(slug="audit").order_by("display_order", "name")
        )
        return api_success(
            "Categories reordered successfully.",
            {"categories": [category_payload(row) for row in refreshed]},
        )


class AdminCategoryDetailAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_modules = ["services", "categories"]

    def patch(self, request, category_id: int):
        row = Category.objects.filter(id=category_id).first()
        if not row:
            return api_error("Category not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        data = request.data if isinstance(request.data, dict) else {}
        updates = []
        if "name" in data:
            name = str(data.get("name") or "").strip()
            if not name:
                return api_error({"name": ["Name is required."]}, error_code="VALIDATION_ERROR")
            row.name = name
            updates.append("name")
        if "slug" in data:
            slug = str(data.get("slug") or "").strip().lower().replace(" ", "-")[:64]
            if not slug:
                return api_error({"slug": ["Slug is required."]}, error_code="VALIDATION_ERROR")
            if Category.objects.filter(slug=slug).exclude(id=row.id).exists():
                return api_error({"slug": ["Slug already exists."]}, error_code="VALIDATION_ERROR")
            row.slug = slug
            updates.append("slug")
        if "display_order" in data and data.get("display_order") not in (None, ""):
            try:
                row.display_order = int(data.get("display_order"))
            except (TypeError, ValueError):
                return api_error({"display_order": ["Must be an integer."]}, error_code="VALIDATION_ERROR")
            updates.append("display_order")
        if "is_active" in data:
            row.is_active = bool(data.get("is_active"))
            updates.append("is_active")
        if not updates:
            return api_error("No fields to update.", error_code="VALIDATION_ERROR")
        row.save(update_fields=[*updates, "updated_at"])
        return api_success("Category updated successfully.", {"category": category_payload(row)})

    def delete(self, request, category_id: int):
        row = Category.objects.filter(id=category_id).first()
        if not row:
            return api_error("Category not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        if row.services.exists():
            return api_error("Cannot delete a category that still has services.", error_code="VALIDATION_ERROR")
        row.delete()
        return api_success("Category deleted successfully.", {"deleted": True})


class AdminServiceFeePlanListCreateAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_modules = ["services", "categories"]

    def get(self, request, service_id: int):
        service = Service.objects.filter(id=service_id).first()
        if not service:
            return api_error("Service not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        rows = list(service.fee_plans.all().order_by("display_order", "id"))
        return api_success(
            "Fee plans fetched successfully.",
            {"service_id": service.id, "plans": [fee_plan_payload(r) for r in rows]},
        )

    def post(self, request, service_id: int):
        service = Service.objects.filter(id=service_id).first()
        if not service:
            return api_error("Service not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        data = request.data if isinstance(request.data, dict) else {}
        label = str(data.get("label") or "").strip()
        plan_code = str(data.get("plan_code") or label).strip().lower().replace(" ", "-")[:64]
        if not label:
            return api_error({"label": ["Label is required."]}, error_code="VALIDATION_ERROR")
        if not plan_code:
            return api_error({"plan_code": ["plan_code is required."]}, error_code="VALIDATION_ERROR")
        if FeePlan.objects.filter(service=service, plan_code=plan_code).exists():
            return api_error({"plan_code": ["Plan code already exists for this service."]}, error_code="VALIDATION_ERROR")
        try:
            fee = _to_decimal(data.get("fee", 0), "fee")
            display_order = int(data.get("display_order") if data.get("display_order") not in (None, "") else 0)
        except ValueError as exc:
            return api_error(str(exc), error_code="VALIDATION_ERROR")
        if display_order <= 0:
            max_order = (
                FeePlan.objects.filter(service=service).order_by("-display_order").values_list("display_order", flat=True).first()
            )
            display_order = int(max_order or 0) + 1
        is_default = bool(data.get("is_default", False))
        if not FeePlan.objects.filter(service=service).exists():
            is_default = True
        with transaction.atomic():
            if is_default:
                FeePlan.objects.filter(service=service, is_default=True).update(is_default=False)
            row = FeePlan.objects.create(
                service=service,
                plan_code=plan_code,
                label=label,
                fee=fee,
                is_default=is_default,
                is_active=bool(data.get("is_active", True)),
                display_order=display_order,
            )
            if row.is_default:
                sync_service_total_from_default_plan(service)
        return api_success(
            "Fee plan created successfully.",
            {"plan": fee_plan_payload(row)},
            http_status=status.HTTP_201_CREATED,
        )


class AdminServiceFeePlanDetailAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_modules = ["services", "categories"]

    def patch(self, request, service_id: int, plan_id: int):
        row = FeePlan.objects.filter(id=plan_id, service_id=service_id).select_related("service").first()
        if not row:
            return api_error("Fee plan not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        data = request.data if isinstance(request.data, dict) else {}
        updates = []
        if "label" in data:
            label = str(data.get("label") or "").strip()
            if not label:
                return api_error({"label": ["Label is required."]}, error_code="VALIDATION_ERROR")
            row.label = label
            updates.append("label")
        if "plan_code" in data:
            code = str(data.get("plan_code") or "").strip().lower().replace(" ", "-")[:64]
            if not code:
                return api_error({"plan_code": ["plan_code is required."]}, error_code="VALIDATION_ERROR")
            if FeePlan.objects.filter(service_id=service_id, plan_code=code).exclude(id=row.id).exists():
                return api_error({"plan_code": ["Plan code already exists for this service."]}, error_code="VALIDATION_ERROR")
            row.plan_code = code
            updates.append("plan_code")
        if "fee" in data and data.get("fee") not in (None, ""):
            try:
                row.fee = _to_decimal(data.get("fee"), "fee")
            except ValueError as exc:
                return api_error(str(exc), error_code="VALIDATION_ERROR")
            updates.append("fee")
        if "display_order" in data and data.get("display_order") not in (None, ""):
            try:
                row.display_order = int(data.get("display_order"))
            except (TypeError, ValueError):
                return api_error({"display_order": ["Must be an integer."]}, error_code="VALIDATION_ERROR")
            updates.append("display_order")
        if "is_active" in data:
            row.is_active = bool(data.get("is_active"))
            updates.append("is_active")
        make_default = "is_default" in data and bool(data.get("is_default"))
        if not updates and not make_default and "is_default" not in data:
            return api_error("No fields to update.", error_code="VALIDATION_ERROR")
        with transaction.atomic():
            if make_default:
                FeePlan.objects.filter(service_id=service_id, is_default=True).exclude(id=row.id).update(is_default=False)
                row.is_default = True
                updates.append("is_default")
            elif "is_default" in data and not bool(data.get("is_default")):
                row.is_default = False
                updates.append("is_default")
            row.save(update_fields=[*dict.fromkeys(updates), "updated_at"])
            if row.is_default or "fee" in updates:
                sync_service_total_from_default_plan(row.service)
        return api_success("Fee plan updated successfully.", {"plan": fee_plan_payload(row)})

    def delete(self, request, service_id: int, plan_id: int):
        row = FeePlan.objects.filter(id=plan_id, service_id=service_id).select_related("service").first()
        if not row:
            return api_error("Fee plan not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        if FeePlan.objects.filter(service_id=service_id).count() <= 1:
            return api_error("Cannot delete the only fee plan for a service.", error_code="VALIDATION_ERROR")
        was_default = row.is_default
        service = row.service
        row.delete()
        if was_default:
            replacement = FeePlan.objects.filter(service=service, is_active=True).order_by("display_order", "id").first()
            if replacement:
                replacement.is_default = True
                replacement.save(update_fields=["is_default", "updated_at"])
                sync_service_total_from_default_plan(service)
        return api_success("Fee plan deleted successfully.", {"deleted": True})
