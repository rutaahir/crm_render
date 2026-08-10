"""Admin CRUD for TaskRoutingRule — service / express / stage → staff."""

from __future__ import annotations

from rest_framework import permissions, status
from rest_framework.views import APIView

from core.auth import StaffJWTAuthentication, StaffRolePermission
from core.models import Category, Service, StaffLeave, StaffUser, Task, TaskRoutingRule
from core.views import api_error, api_success
from django.utils import timezone


EXPRESS_MODES = {"any", "express_only", "standard_only"}
TASK_TYPES = {choice[0] for choice in Task.TASK_TYPE_CHOICES} | {""}
CASE_TYPES = {"", "oci", "evisa", "passport", "apostille", "other"}


def _rule_payload(row: TaskRoutingRule, *, leave_today_ids: set[int] | None = None) -> dict:
    leave_today_ids = leave_today_ids or set()
    on_leave = row.staff_id in leave_today_ids if row.staff_id else False
    return {
        "id": row.id,
        "name": row.name or "",
        "staff_id": row.staff_id,
        "staff_name": row.staff.full_name if row.staff_id else "",
        "staff_role": row.staff.get_role_display() if row.staff_id else "",
        "staff_on_leave_today": on_leave,
        "service_id": row.service_id,
        "service_name": row.service.service_name if row.service_id else None,
        "category_id": row.category_id,
        "category_name": row.category.name if row.category_id else None,
        "express_mode": row.express_mode,
        "task_type": row.task_type or "",
        "case_type": row.case_type or "",
        "pricing_country_slug": row.pricing_country_slug or "",
        "auto_assign": bool(row.auto_assign),
        "is_active": bool(row.is_active),
        "priority": int(row.priority or 0),
        "created_by_id": row.created_by_id,
        "created_by_name": (row.created_by.full_name if row.created_by_id else "") or "",
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _optional_int(raw):
    if raw is None or str(raw).strip() == "":
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return "__invalid__"
    return value if value > 0 else None


def _parse_rule_body(data, *, partial: bool = False) -> tuple[dict | None, str | None]:
    payload: dict = {}

    if not partial or "name" in data:
        payload["name"] = str(data.get("name") or "").strip()[:120]

    if not partial or "staff_id" in data:
        staff_id = _optional_int(data.get("staff_id"))
        if staff_id == "__invalid__":
            return None, "staff_id must be a positive integer."
        if staff_id is None and not partial:
            return None, "staff_id is required."
        if staff_id is not None:
            staff = (
                StaffUser.objects.filter(id=staff_id, is_active=True)
                .exclude(access_scope="easyfly_only")
                .exclude(role="admin")
                .first()
            )
            if not staff:
                return None, "Staff member not found or not assignable."
            payload["staff"] = staff

    if not partial or "service_id" in data:
        service_id = _optional_int(data.get("service_id"))
        if service_id == "__invalid__":
            return None, "service_id must be a positive integer."
        if service_id is None:
            payload["service"] = None
        else:
            service = Service.objects.filter(id=service_id).first()
            if not service:
                return None, "Service not found."
            payload["service"] = service

    if not partial or "category_id" in data:
        category_id = _optional_int(data.get("category_id"))
        if category_id == "__invalid__":
            return None, "category_id must be a positive integer."
        if category_id is None:
            payload["category"] = None
        else:
            category = Category.objects.filter(id=category_id).first()
            if not category:
                return None, "Category not found."
            payload["category"] = category

    if not partial or "express_mode" in data:
        express_mode = str(data.get("express_mode") or "any").strip().lower()
        if express_mode not in EXPRESS_MODES:
            return None, "express_mode must be any, express_only, or standard_only."
        payload["express_mode"] = express_mode

    if not partial or "task_type" in data:
        task_type = str(data.get("task_type") or "").strip().lower()
        if task_type not in TASK_TYPES:
            return None, "Invalid task_type."
        payload["task_type"] = task_type

    if not partial or "case_type" in data:
        case_type = str(data.get("case_type") or "").strip().lower()
        if case_type not in CASE_TYPES:
            return None, "Invalid case_type."
        payload["case_type"] = case_type

    if not partial or "pricing_country_slug" in data:
        payload["pricing_country_slug"] = str(data.get("pricing_country_slug") or "").strip().lower()[:100]

    if not partial or "auto_assign" in data:
        payload["auto_assign"] = bool(data.get("auto_assign", True))

    if not partial or "is_active" in data:
        payload["is_active"] = bool(data.get("is_active", True))

    if not partial or "priority" in data:
        try:
            priority = int(data.get("priority") if data.get("priority") is not None else 100)
        except (TypeError, ValueError):
            return None, "priority must be an integer."
        if priority < 0 or priority > 10000:
            return None, "priority must be between 0 and 10000."
        payload["priority"] = priority

    # Require at least one matcher so a rule is intentional.
    if not partial:
        has_matcher = any(
            [
                payload.get("service") is not None,
                payload.get("category") is not None,
                payload.get("express_mode") in {"express_only", "standard_only"},
                bool(payload.get("task_type")),
                bool(payload.get("case_type")),
                bool(payload.get("pricing_country_slug")),
            ]
        )
        if not has_matcher:
            return None, "Add at least one match: service, category, express, stage, case type, or country."

    return payload, None


def _meta_payload() -> dict:
    return {
        "express_modes": [
            {"value": "any", "label": "Any plan"},
            {"value": "express_only", "label": "Express / urgent only"},
            {"value": "standard_only", "label": "Standard only"},
        ],
        "task_types": [{"value": "", "label": "Any stage"}]
        + [{"value": value, "label": label} for value, label in Task.TASK_TYPE_CHOICES],
        "case_types": [
            {"value": "", "label": "Any case type"},
            {"value": "oci", "label": "OCI"},
            {"value": "evisa", "label": "e-Visa"},
            {"value": "passport", "label": "Passport"},
            {"value": "apostille", "label": "Apostille"},
            {"value": "other", "label": "Other"},
        ],
        "staff": [
            {
                "id": s.id,
                "name": s.full_name,
                "role": s.role,
                "role_label": s.get_role_display(),
            }
            for s in StaffUser.objects.filter(is_active=True)
            .exclude(access_scope="easyfly_only")
            .exclude(role="admin")
            .order_by("full_name", "id")
        ],
        "services": [
            {
                "id": s.id,
                "name": s.service_name,
                "category_id": s.category_id,
                "is_active": s.is_active,
            }
            for s in Service.objects.filter(is_active=True).order_by("service_name")
        ],
        "categories": [
            {"id": c.id, "name": c.name, "slug": c.slug}
            for c in Category.objects.filter(is_active=True).order_by("display_order", "name")
        ],
    }


def _leave_today_staff_ids() -> set[int]:
    today = timezone.localdate()
    return set(
        StaffLeave.objects.filter(date=today, leave_type__in=("full_day", "sick")).values_list(
            "staff_id", flat=True
        )
    )


class AdminTaskRoutingRuleListCreateAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated, StaffRolePermission]
    allowed_staff_roles = ["admin", "ops_manager"]
    required_modules = ["routing"]

    def get(self, request):
        leave_ids = _leave_today_staff_ids()
        rows = (
            TaskRoutingRule.objects.select_related("staff", "service", "category", "created_by")
            .order_by("-priority", "-id")
        )
        return api_success(
            "Routing rules loaded.",
            {
                "rules": [_rule_payload(row, leave_today_ids=leave_ids) for row in rows],
                "meta": _meta_payload(),
            },
        )

    def post(self, request):
        parsed, err = _parse_rule_body(request.data or {}, partial=False)
        if err:
            return api_error(err, error_code="VALIDATION_ERROR")

        creator = request.user if isinstance(request.user, StaffUser) else None
        row = TaskRoutingRule.objects.create(created_by=creator, **parsed)
        row = TaskRoutingRule.objects.select_related("staff", "service", "category", "created_by").get(id=row.id)
        from core.services.task_routing_service import backfill_unassigned_tasks_for_rule

        backfill = backfill_unassigned_tasks_for_rule(row)
        return api_success(
            "Routing rule created.",
            {
                "rule": _rule_payload(row, leave_today_ids=_leave_today_staff_ids()),
                "backfill": backfill,
            },
            http_status=status.HTTP_201_CREATED,
        )


class AdminTaskRoutingRuleDetailAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated, StaffRolePermission]
    allowed_staff_roles = ["admin", "ops_manager"]
    required_modules = ["routing"]

    def get(self, request, rule_id: int):
        row = (
            TaskRoutingRule.objects.select_related("staff", "service", "category", "created_by")
            .filter(id=rule_id)
            .first()
        )
        if not row:
            return api_error("Routing rule not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        return api_success("Routing rule loaded.", {"rule": _rule_payload(row, leave_today_ids=_leave_today_staff_ids())})

    def patch(self, request, rule_id: int):
        row = TaskRoutingRule.objects.filter(id=rule_id).first()
        if not row:
            return api_error("Routing rule not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        parsed, err = _parse_rule_body(request.data or {}, partial=True)
        if err:
            return api_error(err, error_code="VALIDATION_ERROR")
        if not parsed:
            return api_error("No fields to update.", error_code="VALIDATION_ERROR")

        for key, value in parsed.items():
            setattr(row, key, value)
        row.save()

        # After partial update, ensure at least one matcher remains.
        has_matcher = any(
            [
                row.service_id,
                row.category_id,
                row.express_mode in {"express_only", "standard_only"},
                bool(row.task_type),
                bool(row.case_type),
                bool(row.pricing_country_slug),
            ]
        )
        if not has_matcher:
            return api_error(
                "Rule must keep at least one match: service, category, express, stage, or case type.",
                error_code="VALIDATION_ERROR",
            )

        row = TaskRoutingRule.objects.select_related("staff", "service", "category", "created_by").get(id=row.id)
        from core.services.task_routing_service import backfill_unassigned_tasks_for_rule

        backfill = backfill_unassigned_tasks_for_rule(row)
        return api_success(
            "Routing rule updated.",
            {
                "rule": _rule_payload(row, leave_today_ids=_leave_today_staff_ids()),
                "backfill": backfill,
            },
        )

    def delete(self, request, rule_id: int):
        row = TaskRoutingRule.objects.filter(id=rule_id).first()
        if not row:
            return api_error("Routing rule not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        row.delete()
        return api_success("Routing rule deleted.", {"id": rule_id})
