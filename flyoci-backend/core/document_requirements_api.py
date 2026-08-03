"""DocumentRequirement catalog — public read + admin CRUD (nested under services)."""

from __future__ import annotations

from rest_framework import status
from rest_framework.views import APIView

from core.auth import StaffJWTAuthentication, StaffRolePermission
from core.models import DocumentRequirement, Service
from core.views import api_error, api_success


def _requirement_payload(row: DocumentRequirement) -> dict:
    return {
        "id": row.id,
        "service_id": row.service_id,
        "code": row.code,
        "name": row.name,
        "description": row.description,
        "mistakes": row.mistakes,
        "sample": row.sample,
        "is_mandatory": row.is_mandatory,
        "display_order": row.display_order,
        "is_active": row.is_active,
        "show_when_question_code": row.show_when_question_code or "",
        "show_when_value": row.show_when_value or "",
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _normalize_code(raw: str) -> str:
    code = (raw or "").strip().lower().replace(" ", "-")
    return code[:64]


class PublicServiceDocumentRequirementsAPIView(APIView):
    """AllowAny read of active document requirements for a service_type."""

    authentication_classes = []
    permission_classes = []

    def get(self, request, service_type: str):
        key = (service_type or "").strip().lower().replace("-", "_")
        service = Service.objects.filter(service_type=key).order_by("id").first()
        if not service:
            service = Service.objects.filter(service_type=key.replace("_", "-")).order_by("id").first()

        if not service:
            return api_success(
                "No service found for document requirements.",
                {"service_type": key, "service_id": None, "requirements": []},
            )

        rows = list(
            DocumentRequirement.objects.filter(service=service, is_active=True).order_by(
                "display_order", "id"
            )
        )
        return api_success(
            "Document requirements fetched successfully.",
            {
                "service_type": service.service_type,
                "service_id": service.id,
                "service_is_active": service.is_active,
                "requirements": [_requirement_payload(row) for row in rows],
            },
        )


class AdminServiceDocumentRequirementListCreateAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_modules = ["services", "categories"]

    def get(self, request, service_id: int):
        service = Service.objects.filter(id=service_id).first()
        if not service:
            return api_error("Service not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        include_inactive = str(request.query_params.get("include_inactive") or "1").lower() not in {
            "0",
            "false",
            "no",
        }
        queryset = DocumentRequirement.objects.filter(service=service)
        if not include_inactive:
            queryset = queryset.filter(is_active=True)
        rows = list(queryset.order_by("display_order", "id"))
        return api_success(
            "Document requirements fetched successfully.",
            {
                "service_id": service.id,
                "service_type": service.service_type,
                "requirements": [_requirement_payload(row) for row in rows],
            },
        )

    def post(self, request, service_id: int):
        service = Service.objects.filter(id=service_id).first()
        if not service:
            return api_error("Service not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        data = request.data if isinstance(request.data, dict) else {}
        name = str(data.get("name") or "").strip()
        code = _normalize_code(str(data.get("code") or name))
        if not name:
            return api_error({"name": ["Name is required."]}, error_code="VALIDATION_ERROR")
        if not code:
            return api_error({"code": ["Code is required."]}, error_code="VALIDATION_ERROR")
        if DocumentRequirement.objects.filter(service=service, code=code).exists():
            return api_error({"code": ["A document with this code already exists for the service."]}, error_code="VALIDATION_ERROR")

        try:
            display_order = int(data.get("display_order") if data.get("display_order") not in (None, "") else 0)
        except (TypeError, ValueError):
            return api_error({"display_order": ["Must be an integer."]}, error_code="VALIDATION_ERROR")

        if display_order <= 0:
            max_order = (
                DocumentRequirement.objects.filter(service=service)
                .order_by("-display_order")
                .values_list("display_order", flat=True)
                .first()
            )
            display_order = int(max_order or 0) + 1

        row = DocumentRequirement.objects.create(
            service=service,
            code=code,
            name=name,
            description=str(data.get("description") or "").strip(),
            mistakes=str(data.get("mistakes") or "").strip(),
            sample=str(data.get("sample") or "").strip(),
            is_mandatory=bool(data.get("is_mandatory", True)),
            display_order=display_order,
            is_active=bool(data.get("is_active", True)),
            show_when_question_code=str(data.get("show_when_question_code") or "").strip()[:64],
            show_when_value=str(data.get("show_when_value") or "").strip()[:255],
        )
        return api_success(
            "Document requirement created successfully.",
            {"requirement": _requirement_payload(row)},
            http_status=status.HTTP_201_CREATED,
        )


class AdminServiceDocumentRequirementDetailAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_modules = ["services", "categories"]

    def patch(self, request, service_id: int, requirement_id: int):
        row = DocumentRequirement.objects.filter(id=requirement_id, service_id=service_id).select_related("service").first()
        if not row:
            return api_error("Document requirement not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        data = request.data if isinstance(request.data, dict) else {}
        updates = []

        if "name" in data:
            name = str(data.get("name") or "").strip()
            if not name:
                return api_error({"name": ["Name is required."]}, error_code="VALIDATION_ERROR")
            row.name = name
            updates.append("name")

        if "code" in data:
            code = _normalize_code(str(data.get("code") or ""))
            if not code:
                return api_error({"code": ["Code is required."]}, error_code="VALIDATION_ERROR")
            if DocumentRequirement.objects.filter(service_id=service_id, code=code).exclude(id=row.id).exists():
                return api_error({"code": ["A document with this code already exists for the service."]}, error_code="VALIDATION_ERROR")
            row.code = code
            updates.append("code")

        for field in ("description", "mistakes", "sample"):
            if field in data:
                setattr(row, field, str(data.get(field) or "").strip())
                updates.append(field)

        if "is_mandatory" in data:
            row.is_mandatory = bool(data.get("is_mandatory"))
            updates.append("is_mandatory")

        if "is_active" in data:
            row.is_active = bool(data.get("is_active"))
            updates.append("is_active")

        if "show_when_question_code" in data:
            row.show_when_question_code = str(data.get("show_when_question_code") or "").strip()[:64]
            updates.append("show_when_question_code")

        if "show_when_value" in data:
            row.show_when_value = str(data.get("show_when_value") or "").strip()[:255]
            updates.append("show_when_value")

        if "display_order" in data and data.get("display_order") not in (None, ""):
            try:
                row.display_order = int(data.get("display_order"))
            except (TypeError, ValueError):
                return api_error({"display_order": ["Must be an integer."]}, error_code="VALIDATION_ERROR")
            updates.append("display_order")

        if not updates:
            return api_error("No fields to update.", error_code="VALIDATION_ERROR")

        row.save(update_fields=[*updates, "updated_at"])
        return api_success("Document requirement updated successfully.", {"requirement": _requirement_payload(row)})

    def delete(self, request, service_id: int, requirement_id: int):
        row = DocumentRequirement.objects.filter(id=requirement_id, service_id=service_id).first()
        if not row:
            return api_error("Document requirement not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        row.delete()
        return api_success("Document requirement deleted successfully.", {"deleted": True})


class AdminServiceDocumentRequirementReorderAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_modules = ["services", "categories"]

    def post(self, request, service_id: int):
        service = Service.objects.filter(id=service_id).first()
        if not service:
            return api_error("Service not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        data = request.data if isinstance(request.data, dict) else {}
        ordered_ids = data.get("ordered_ids") or data.get("ids") or []
        if not isinstance(ordered_ids, list) or not ordered_ids:
            return api_error({"ordered_ids": ["Provide an ordered list of requirement ids."]}, error_code="VALIDATION_ERROR")

        try:
            normalized_ids = [int(value) for value in ordered_ids]
        except (TypeError, ValueError):
            return api_error({"ordered_ids": ["Ids must be integers."]}, error_code="VALIDATION_ERROR")

        rows = {
            row.id: row
            for row in DocumentRequirement.objects.filter(service=service, id__in=normalized_ids)
        }
        if len(rows) != len(set(normalized_ids)):
            return api_error("One or more document requirement ids are invalid for this service.", error_code="VALIDATION_ERROR")

        for index, requirement_id in enumerate(normalized_ids, start=1):
            row = rows[requirement_id]
            if row.display_order != index:
                row.display_order = index
                row.save(update_fields=["display_order", "updated_at"])

        refreshed = list(DocumentRequirement.objects.filter(service=service).order_by("display_order", "id"))
        return api_success(
            "Document requirements reordered successfully.",
            {"requirements": [_requirement_payload(row) for row in refreshed]},
        )
