"""ServiceQuestion catalog — public read + admin CRUD (nested under services)."""

from __future__ import annotations

from rest_framework import status
from rest_framework.views import APIView

from core.auth import StaffJWTAuthentication, StaffRolePermission
from core.models import DocumentRequirement, Service, ServiceQuestion
from core.views import api_error, api_success


def _question_payload(row: ServiceQuestion) -> dict:
    options = row.options if isinstance(row.options, list) else []
    options_by_answer = row.options_by_answer if isinstance(row.options_by_answer, dict) else {}
    return {
        "id": row.id,
        "service_id": row.service_id,
        "code": row.code,
        "label": row.label,
        "question_type": row.question_type,
        "options": options,
        "depends_on_code": row.depends_on_code or "",
        "options_by_answer": options_by_answer,
        "help_text": row.help_text or "",
        "is_required": row.is_required,
        "display_order": row.display_order,
        "is_active": row.is_active,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _normalize_code(raw: str) -> str:
    code = (raw or "").strip()
    # Preserve camelCase codes used by the audit journey (journeyType, nameChanged).
    if not code:
        return ""
    return code[:64]


def _normalize_options(raw, *, max_items: int = 32) -> list[str]:
    if raw is None:
        return []
    limit = max(1, int(max_items))
    if isinstance(raw, str):
        parts = [part.strip() for part in raw.replace("\n", ",").split(",")]
        return [part for part in parts if part][:limit]
    if isinstance(raw, list):
        out: list[str] = []
        for item in raw:
            text = str(item or "").strip()
            if text:
                out.append(text[:255])
            if len(out) >= limit:
                break
        return out
    return []


def _normalize_options_by_answer(raw) -> dict[str, list[str]]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, list[str]] = {}
    for key, value in raw.items():
        parent = str(key or "").strip()[:255]
        if not parent:
            continue
        children = _normalize_options(value, max_items=120)
        if children:
            out[parent] = children
        if len(out) >= 64:
            break
    return out


def _validate_cascading_fields(
    *,
    question_type: str,
    options: list[str],
    depends_on_code: str,
    options_by_answer: dict[str, list[str]],
    service_id: int | None = None,
    self_code: str | None = None,
):
    if question_type == "country":
        if len(options) < 1:
            return {"options": ["Add at least one country."]}
        return None
    if options_by_answer and not depends_on_code:
        return {"depends_on_code": ["Required when options_by_answer is set."]}
    if depends_on_code and self_code and depends_on_code == self_code:
        return {"depends_on_code": ["A question cannot depend on itself."]}
    if depends_on_code and service_id:
        parent = ServiceQuestion.objects.filter(service_id=service_id, code=depends_on_code).first()
        if not parent:
            return {"depends_on_code": ["Parent question code was not found on this service."]}
    if question_type == "single" and len(options) < 2 and not options_by_answer:
        return {"options": ["Provide at least two options, or configure options_by_answer for cascading."]}
    return None


VALID_QUESTION_TYPES = {"single", "yes_no", "text", "date", "country"}
OPTIONLESS_QUESTION_TYPES = {"text", "date"}


def _find_service_by_type(service_type: str) -> Service | None:
    key = (service_type or "").strip().lower().replace("-", "_")
    service = Service.objects.filter(service_type=key).order_by("id").first()
    if not service:
        service = Service.objects.filter(service_type=key.replace("_", "-")).order_by("id").first()
    return service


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


class PublicServiceQuestionsAPIView(APIView):
    """AllowAny read of active questionnaire questions for a service_type."""

    authentication_classes = []
    permission_classes = []

    def get(self, request, service_type: str):
        service = _find_service_by_type(service_type)
        key = (service_type or "").strip().lower().replace("-", "_")
        if not service:
            return api_success(
                "No service found for questionnaire.",
                {"service_type": key, "service_id": None, "questions": []},
            )

        rows = list(
            ServiceQuestion.objects.filter(service=service, is_active=True).order_by("display_order", "id")
        )
        return api_success(
            "Questionnaire fetched successfully.",
            {
                "service_type": service.service_type,
                "service_id": service.id,
                "service_is_active": service.is_active,
                "questions": [_question_payload(row) for row in rows],
            },
        )


class PublicServiceResolveChecklistAPIView(APIView):
    """Resolve personalised checklist from questionnaire answers."""

    authentication_classes = []
    permission_classes = []

    def post(self, request, service_type: str):
        service = _find_service_by_type(service_type)
        key = (service_type or "").strip().lower().replace("-", "_")
        if not service:
            return api_success(
                "No service found for checklist resolve.",
                {"service_type": key, "service_id": None, "requirements": [], "questions": []},
            )

        data = request.data if isinstance(request.data, dict) else {}
        answers_raw = data.get("answers") if isinstance(data.get("answers"), dict) else {}
        answers = {str(k): "" if v is None else str(v) for k, v in answers_raw.items()}

        questions = list(
            ServiceQuestion.objects.filter(service=service, is_active=True).order_by("display_order", "id")
        )
        requirements = list(
            DocumentRequirement.objects.filter(service=service, is_active=True).order_by("display_order", "id")
        )
        matched = [row for row in requirements if row.matches_answers(answers)]

        return api_success(
            "Checklist resolved successfully.",
            {
                "service_type": service.service_type,
                "service_id": service.id,
                "answers": answers,
                "questions": [_question_payload(row) for row in questions],
                "requirements": [_requirement_payload(row) for row in matched],
            },
        )


class AdminServiceQuestionListCreateAPIView(APIView):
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
        queryset = ServiceQuestion.objects.filter(service=service)
        if not include_inactive:
            queryset = queryset.filter(is_active=True)
        rows = list(queryset.order_by("display_order", "id"))
        return api_success(
            "Questions fetched successfully.",
            {
                "service_id": service.id,
                "service_type": service.service_type,
                "questions": [_question_payload(row) for row in rows],
            },
        )

    def post(self, request, service_id: int):
        service = Service.objects.filter(id=service_id).first()
        if not service:
            return api_error("Service not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        data = request.data if isinstance(request.data, dict) else {}
        label = str(data.get("label") or "").strip()
        code = _normalize_code(str(data.get("code") or label))
        if not label:
            return api_error({"label": ["Label is required."]}, error_code="VALIDATION_ERROR")
        if not code:
            return api_error({"code": ["Code is required."]}, error_code="VALIDATION_ERROR")
        if ServiceQuestion.objects.filter(service=service, code=code).exists():
            return api_error(
                {"code": ["A question with this code already exists for the service."]},
                error_code="VALIDATION_ERROR",
            )

        question_type = str(data.get("question_type") or "single").strip().lower()
        if question_type not in VALID_QUESTION_TYPES:
            return api_error({"question_type": ["Must be single, yes_no, text, date, or country."]}, error_code="VALIDATION_ERROR")

        options = _normalize_options(data.get("options"), max_items=120)
        if question_type == "yes_no" and not options:
            options = ["Yes", "No"]
        if question_type in OPTIONLESS_QUESTION_TYPES:
            options = []
        if question_type == "country":
            depends_on_code = ""
            options_by_answer = {}
        else:
            depends_on_code = _normalize_code(str(data.get("depends_on_code") or ""))
            options_by_answer = _normalize_options_by_answer(data.get("options_by_answer"))
        cascade_error = _validate_cascading_fields(
            question_type=question_type,
            options=options,
            depends_on_code=depends_on_code,
            options_by_answer=options_by_answer,
            service_id=service.id,
            self_code=code,
        )
        if cascade_error:
            return api_error(cascade_error, error_code="VALIDATION_ERROR")

        try:
            display_order = int(data.get("display_order") if data.get("display_order") not in (None, "") else 0)
        except (TypeError, ValueError):
            return api_error({"display_order": ["Must be an integer."]}, error_code="VALIDATION_ERROR")

        if display_order <= 0:
            max_order = (
                ServiceQuestion.objects.filter(service=service)
                .order_by("-display_order")
                .values_list("display_order", flat=True)
                .first()
            )
            display_order = int(max_order or 0) + 1

        row = ServiceQuestion.objects.create(
            service=service,
            code=code,
            label=label,
            question_type=question_type,
            options=options,
            depends_on_code=depends_on_code,
            options_by_answer=options_by_answer,
            help_text=str(data.get("help_text") or "").strip()[:512],
            is_required=bool(data.get("is_required", True)),
            display_order=display_order,
            is_active=bool(data.get("is_active", True)),
        )
        return api_success(
            "Question created successfully.",
            {"question": _question_payload(row)},
            http_status=status.HTTP_201_CREATED,
        )


class AdminServiceQuestionDetailAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_modules = ["services", "categories"]

    def patch(self, request, service_id: int, question_id: int):
        row = ServiceQuestion.objects.filter(id=question_id, service_id=service_id).select_related("service").first()
        if not row:
            return api_error("Question not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        data = request.data if isinstance(request.data, dict) else {}
        updates = []

        if "label" in data:
            label = str(data.get("label") or "").strip()
            if not label:
                return api_error({"label": ["Label is required."]}, error_code="VALIDATION_ERROR")
            row.label = label
            updates.append("label")

        if "code" in data:
            code = _normalize_code(str(data.get("code") or ""))
            if not code:
                return api_error({"code": ["Code is required."]}, error_code="VALIDATION_ERROR")
            if ServiceQuestion.objects.filter(service_id=service_id, code=code).exclude(id=row.id).exists():
                return api_error(
                    {"code": ["A question with this code already exists for the service."]},
                    error_code="VALIDATION_ERROR",
                )
            row.code = code
            updates.append("code")

        if "question_type" in data:
            question_type = str(data.get("question_type") or "").strip().lower()
            if question_type not in VALID_QUESTION_TYPES:
                return api_error(
                    {"question_type": ["Must be single, yes_no, text, date, or country."]},
                    error_code="VALIDATION_ERROR",
                )
            row.question_type = question_type
            updates.append("question_type")
            if question_type in OPTIONLESS_QUESTION_TYPES:
                row.options = []
                updates.append("options")
            if question_type == "country":
                row.depends_on_code = ""
                row.options_by_answer = {}
                updates.extend(["depends_on_code", "options_by_answer"])

        if "options" in data:
            options = _normalize_options(data.get("options"), max_items=120)
            effective_type = row.question_type
            effective_map = (
                _normalize_options_by_answer(data.get("options_by_answer"))
                if "options_by_answer" in data
                else (row.options_by_answer if isinstance(row.options_by_answer, dict) else {})
            )
            if effective_type == "single" and len(options) < 2 and not effective_map:
                return api_error(
                    {"options": ["Provide at least two options, or configure options_by_answer for cascading."]},
                    error_code="VALIDATION_ERROR",
                )
            if effective_type == "country" and len(options) < 1:
                return api_error({"options": ["Add at least one country."]}, error_code="VALIDATION_ERROR")
            if effective_type == "yes_no" and not options:
                options = ["Yes", "No"]
            row.options = options
            updates.append("options")

        if "depends_on_code" in data and row.question_type != "country":
            depends_on_code = _normalize_code(str(data.get("depends_on_code") or ""))
            row.depends_on_code = depends_on_code
            updates.append("depends_on_code")

        if "options_by_answer" in data and row.question_type != "country":
            row.options_by_answer = _normalize_options_by_answer(data.get("options_by_answer"))
            updates.append("options_by_answer")

        # Re-validate cascading after potential field updates.
        if any(field in updates for field in ("options", "depends_on_code", "options_by_answer", "question_type", "code")):
            # Country questions never use cascading parent maps.
            if row.question_type == "country":
                row.depends_on_code = ""
                row.options_by_answer = {}
            cascade_error = _validate_cascading_fields(
                question_type=row.question_type,
                options=row.options if isinstance(row.options, list) else [],
                depends_on_code=row.depends_on_code or "",
                options_by_answer=row.options_by_answer if isinstance(row.options_by_answer, dict) else {},
                service_id=service_id,
                self_code=row.code,
            )
            if cascade_error:
                return api_error(cascade_error, error_code="VALIDATION_ERROR")

        if "help_text" in data:
            row.help_text = str(data.get("help_text") or "").strip()[:512]
            updates.append("help_text")

        if "is_required" in data:
            row.is_required = bool(data.get("is_required"))
            updates.append("is_required")

        if "is_active" in data:
            row.is_active = bool(data.get("is_active"))
            updates.append("is_active")

        if "display_order" in data and data.get("display_order") not in (None, ""):
            try:
                row.display_order = int(data.get("display_order"))
            except (TypeError, ValueError):
                return api_error({"display_order": ["Must be an integer."]}, error_code="VALIDATION_ERROR")
            updates.append("display_order")

        if not updates:
            return api_error("No fields to update.", error_code="VALIDATION_ERROR")

        row.save(update_fields=[*updates, "updated_at"])
        return api_success("Question updated successfully.", {"question": _question_payload(row)})

    def delete(self, request, service_id: int, question_id: int):
        row = ServiceQuestion.objects.filter(id=question_id, service_id=service_id).first()
        if not row:
            return api_error("Question not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        row.delete()
        return api_success("Question deleted successfully.", {"deleted": True})


class AdminServiceQuestionReorderAPIView(APIView):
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
            return api_error({"ordered_ids": ["Provide an ordered list of question ids."]}, error_code="VALIDATION_ERROR")

        try:
            normalized_ids = [int(value) for value in ordered_ids]
        except (TypeError, ValueError):
            return api_error({"ordered_ids": ["Ids must be integers."]}, error_code="VALIDATION_ERROR")

        rows = {
            row.id: row
            for row in ServiceQuestion.objects.filter(service=service, id__in=normalized_ids)
        }
        if len(rows) != len(set(normalized_ids)):
            return api_error("One or more question ids are invalid for this service.", error_code="VALIDATION_ERROR")

        for index, question_id in enumerate(normalized_ids, start=1):
            row = rows[question_id]
            if row.display_order != index:
                row.display_order = index
                row.save(update_fields=["display_order", "updated_at"])

        refreshed = list(ServiceQuestion.objects.filter(service=service).order_by("display_order", "id"))
        return api_success(
            "Questions reordered successfully.",
            {"questions": [_question_payload(row) for row in refreshed]},
        )
