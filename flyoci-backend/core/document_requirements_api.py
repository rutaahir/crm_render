"""DocumentRequirement catalog — public read + admin CRUD (nested under services)."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from rest_framework import status
from rest_framework.views import APIView

from core.auth import StaffJWTAuthentication, StaffRolePermission
from core.models import DocumentRequirement, Service
from core.views import api_error, api_success

# Sibling catalog types that share another service's document list when empty.
CHECKLIST_FALLBACK_TYPES = {
    "passport_services": "passport_renewal",
    "uk_passport_renewal": "passport_renewal",
}


def find_service_by_type(service_type: str):
    key = (service_type or "").strip().lower().replace("-", "_")
    service = Service.objects.filter(service_type=key).order_by("id").first()
    if not service:
        service = Service.objects.filter(service_type=key.replace("_", "-")).order_by("id").first()
    return service


def load_active_requirements_for_service(service):
    """Active DocumentRequirement rows, falling back to a sibling catalog if empty."""
    rows = list(
        DocumentRequirement.objects.filter(service=service, is_active=True).order_by("display_order", "id")
    )
    if rows:
        return rows
    fallback_key = CHECKLIST_FALLBACK_TYPES.get((service.service_type or "").strip().lower().replace("-", "_"))
    if not fallback_key:
        return []
    fallback = find_service_by_type(fallback_key)
    if not fallback or fallback.id == service.id:
        return []
    return list(
        DocumentRequirement.objects.filter(service=fallback, is_active=True).order_by("display_order", "id")
    )

# Known upload extensions admins can configure. Unknown values are rejected.
ALLOWED_FILE_TYPE_CHOICES = frozenset(
    {"pdf", "jpg", "jpeg", "png", "webp", "heic", "doc", "docx"}
)


def _normalize_file_types(raw) -> list[str] | None:
    """Return normalized extension list, or None if invalid."""
    if raw is None:
        return []
    if isinstance(raw, str):
        values = [part.strip() for part in raw.replace(";", ",").split(",")]
    elif isinstance(raw, (list, tuple)):
        values = list(raw)
    else:
        return None

    normalized: list[str] = []
    seen: set[str] = set()
    for value in values:
        ext = str(value or "").strip().lower().lstrip(".")
        if not ext:
            continue
        if ext == "jpeg":
            ext = "jpg"
        if ext not in ALLOWED_FILE_TYPE_CHOICES:
            return None
        if ext not in seen:
            seen.add(ext)
            normalized.append(ext)
    return normalized


def _parse_max_file_size_mb(raw) -> tuple[Decimal | None, str | None]:
    """Return (value, error_message). Blank/null → (None, None)."""
    if raw in (None, ""):
        return None, None
    try:
        value = Decimal(str(raw).strip())
    except (InvalidOperation, TypeError, ValueError, AttributeError):
        return None, "Must be a number (MB)."
    if value <= 0:
        return None, "Must be greater than 0."
    if value > Decimal("500"):
        return None, "Must be 500 MB or less."
    return value.quantize(Decimal("0.01")), None


def _requirement_payload(row: DocumentRequirement) -> dict:
    types = row.allowed_file_types if isinstance(row.allowed_file_types, list) else []
    max_mb = row.max_file_size_mb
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
        "allowed_file_types": [str(t).lower().lstrip(".") for t in types if t],
        "max_file_size_mb": float(max_mb) if max_mb is not None else None,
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
        service = find_service_by_type(key)

        if not service:
            return api_success(
                "No service found for document requirements.",
                {"service_type": key, "service_id": None, "requirements": []},
            )

        rows = load_active_requirements_for_service(service)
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

        allowed_types = _normalize_file_types(data.get("allowed_file_types"))
        if allowed_types is None:
            return api_error(
                {
                    "allowed_file_types": [
                        f"Use a list of: {', '.join(sorted(ALLOWED_FILE_TYPE_CHOICES))}."
                    ]
                },
                error_code="VALIDATION_ERROR",
            )
        max_size, max_size_error = _parse_max_file_size_mb(data.get("max_file_size_mb"))
        if max_size_error:
            return api_error({"max_file_size_mb": [max_size_error]}, error_code="VALIDATION_ERROR")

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
            allowed_file_types=allowed_types,
            max_file_size_mb=max_size,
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

        if "allowed_file_types" in data:
            allowed_types = _normalize_file_types(data.get("allowed_file_types"))
            if allowed_types is None:
                return api_error(
                    {
                        "allowed_file_types": [
                            f"Use a list of: {', '.join(sorted(ALLOWED_FILE_TYPE_CHOICES))}."
                        ]
                    },
                    error_code="VALIDATION_ERROR",
                )
            row.allowed_file_types = allowed_types
            updates.append("allowed_file_types")

        if "max_file_size_mb" in data:
            max_size, max_size_error = _parse_max_file_size_mb(data.get("max_file_size_mb"))
            if max_size_error:
                return api_error({"max_file_size_mb": [max_size_error]}, error_code="VALIDATION_ERROR")
            row.max_file_size_mb = max_size
            updates.append("max_file_size_mb")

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
