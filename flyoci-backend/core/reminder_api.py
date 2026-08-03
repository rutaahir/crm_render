"""ServiceReminder catalog — admin CRUD nested under services."""

from __future__ import annotations

from rest_framework import status
from rest_framework.views import APIView

from core.auth import StaffJWTAuthentication, StaffRolePermission
from core.models import Service, ServiceReminder
from core.views import api_error, api_success


def _reminder_payload(row: ServiceReminder) -> dict:
    return {
        "id": row.id,
        "service_id": row.service_id,
        "title": row.title,
        "delay_days": row.delay_days,
        "email_subject": row.email_subject,
        "email_body": row.email_body,
        "is_active": row.is_active,
        "display_order": row.display_order,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


class AdminServiceReminderListCreateAPIView(APIView):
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
        queryset = ServiceReminder.objects.filter(service=service)
        if not include_inactive:
            queryset = queryset.filter(is_active=True)
        rows = list(queryset.order_by("display_order", "id"))
        return api_success(
            "Reminders fetched successfully.",
            {
                "service_id": service.id,
                "service_type": service.service_type,
                "reminders": [_reminder_payload(row) for row in rows],
            },
        )

    def post(self, request, service_id: int):
        service = Service.objects.filter(id=service_id).first()
        if not service:
            return api_error("Service not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        data = request.data if isinstance(request.data, dict) else {}
        title = str(data.get("title") or "").strip()[:120]
        email_subject = str(data.get("email_subject") or "").strip()[:255]
        email_body = str(data.get("email_body") or "").strip()
        if not title:
            return api_error({"title": ["Title is required."]}, error_code="VALIDATION_ERROR")
        if not email_subject:
            return api_error({"email_subject": ["Email subject is required."]}, error_code="VALIDATION_ERROR")
        if not email_body:
            return api_error({"email_body": ["Email message is required."]}, error_code="VALIDATION_ERROR")

        try:
            delay_days = int(data.get("delay_days") if data.get("delay_days") not in (None, "") else -1)
        except (TypeError, ValueError):
            return api_error({"delay_days": ["Must be a whole number of days."]}, error_code="VALIDATION_ERROR")
        if delay_days < 1:
            return api_error(
                {"delay_days": ["Send after (days) must be at least 1."]},
                error_code="VALIDATION_ERROR",
            )

        try:
            display_order = int(data.get("display_order") if data.get("display_order") not in (None, "") else 0)
        except (TypeError, ValueError):
            return api_error({"display_order": ["Must be an integer."]}, error_code="VALIDATION_ERROR")

        if display_order <= 0:
            max_order = (
                ServiceReminder.objects.filter(service=service)
                .order_by("-display_order")
                .values_list("display_order", flat=True)
                .first()
            )
            display_order = int(max_order or 0) + 1

        row = ServiceReminder.objects.create(
            service=service,
            title=title,
            delay_days=delay_days,
            email_subject=email_subject,
            email_body=email_body,
            display_order=display_order,
            is_active=bool(data.get("is_active", True)),
        )
        return api_success(
            "Reminder created successfully.",
            {"reminder": _reminder_payload(row)},
            http_status=status.HTTP_201_CREATED,
        )


class AdminServiceReminderDetailAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_modules = ["services", "categories"]

    def patch(self, request, service_id: int, reminder_id: int):
        row = ServiceReminder.objects.filter(id=reminder_id, service_id=service_id).select_related("service").first()
        if not row:
            return api_error("Reminder not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        data = request.data if isinstance(request.data, dict) else {}
        updates = []

        if "title" in data:
            title = str(data.get("title") or "").strip()[:120]
            if not title:
                return api_error({"title": ["Title is required."]}, error_code="VALIDATION_ERROR")
            row.title = title
            updates.append("title")

        if "delay_days" in data and data.get("delay_days") not in (None, ""):
            try:
                delay_days = int(data.get("delay_days"))
            except (TypeError, ValueError):
                return api_error({"delay_days": ["Must be a whole number of days."]}, error_code="VALIDATION_ERROR")
            if delay_days < 1:
                return api_error(
                    {"delay_days": ["Send after (days) must be at least 1."]},
                    error_code="VALIDATION_ERROR",
                )
            row.delay_days = delay_days
            updates.append("delay_days")

        if "email_subject" in data:
            email_subject = str(data.get("email_subject") or "").strip()[:255]
            if not email_subject:
                return api_error({"email_subject": ["Email subject is required."]}, error_code="VALIDATION_ERROR")
            row.email_subject = email_subject
            updates.append("email_subject")

        if "email_body" in data:
            email_body = str(data.get("email_body") or "").strip()
            if not email_body:
                return api_error({"email_body": ["Email message is required."]}, error_code="VALIDATION_ERROR")
            row.email_body = email_body
            updates.append("email_body")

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
        return api_success("Reminder updated successfully.", {"reminder": _reminder_payload(row)})

    def delete(self, request, service_id: int, reminder_id: int):
        row = ServiceReminder.objects.filter(id=reminder_id, service_id=service_id).first()
        if not row:
            return api_error("Reminder not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        row.delete()
        return api_success("Reminder deleted successfully.", {"deleted": True})
