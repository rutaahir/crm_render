"""Staff leave APIs for calendar + self-service availability."""

from __future__ import annotations

from calendar import monthrange
from datetime import date, datetime

from rest_framework import permissions, status
from rest_framework.views import APIView

from core.auth import StaffJWTAuthentication, StaffRolePermission
from core.models import StaffLeave, StaffUser
from core.views import api_error, api_success


VALID_LEAVE_TYPES = {"full_day", "half_day", "sick", "other"}


def _parse_date(raw) -> date | None:
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _leave_payload(row: StaffLeave) -> dict:
    return {
        "id": row.id,
        "staff_id": row.staff_id,
        "staff_name": row.staff.full_name if row.staff_id else "",
        "staff_role": row.staff.role if row.staff_id else "",
        "marked_by_id": row.marked_by_id,
        "marked_by_name": (row.marked_by.full_name if row.marked_by_id else "") or "",
        "date": row.date.isoformat(),
        "leave_type": row.leave_type,
        "reason": row.reason or "",
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _upsert_leave(*, staff: StaffUser, marked_by: StaffUser | None, leave_date: date, leave_type: str, reason: str):
    row, _created = StaffLeave.objects.update_or_create(
        staff=staff,
        date=leave_date,
        defaults={
            "leave_type": leave_type,
            "reason": reason,
            "marked_by": marked_by,
        },
    )
    # If leave is for today and this staff still holds express tickets, alert + email admin.
    try:
        from core.services.staff_leave_express_alert_service import (
            notify_admin_if_leave_has_express_tickets,
        )

        notify_admin_if_leave_has_express_tickets(staff_user=staff, leave=row, send_email=True)
    except Exception:
        # Leave save must not fail if alerting/email fails.
        import logging

        logging.getLogger(__name__).exception(
            "Leave express-ticket admin notify failed for staff_id=%s leave_id=%s",
            getattr(staff, "id", None),
            row.id,
        )
    return row


def _month_window(month: int, year: int) -> tuple[date, date]:
    last_day = monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last_day)


class StaffSelfLeaveAPIView(APIView):
    """Staff mark / list their own leave (self-scoped)."""

    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated, StaffRolePermission]
    # Any authenticated staff console role may manage their own leave.
    allowed_staff_roles = ["admin", "ops_manager", "case_processor", "reviewer", "support_agent"]

    def get(self, request):
        staff = request.user
        if not isinstance(staff, StaffUser):
            return api_error("Staff authentication required.", error_code="UNAUTHORIZED", http_status=status.HTTP_401_UNAUTHORIZED)

        now = datetime.now().date()
        try:
            month = int(request.query_params.get("month") or now.month)
            year = int(request.query_params.get("year") or now.year)
        except (TypeError, ValueError):
            return api_error("month and year must be integers.", error_code="VALIDATION_ERROR")

        if month < 1 or month > 12 or year < 2000 or year > 2100:
            return api_error("Invalid month or year.", error_code="VALIDATION_ERROR")

        start, end = _month_window(month, year)
        rows = (
            StaffLeave.objects.filter(staff=staff, date__gte=start, date__lte=end)
            .select_related("staff", "marked_by")
            .order_by("date")
        )
        today = datetime.now().date()
        on_leave_today = StaffLeave.objects.filter(staff=staff, date=today).exists()
        return api_success(
            "Leave loaded.",
            {
                "month": month,
                "year": year,
                "on_leave_today": on_leave_today,
                "entries": [_leave_payload(row) for row in rows],
                "colleagues": [
                    {
                        "id": s.id,
                        "name": s.full_name,
                        "role": s.role,
                    }
                    for s in StaffUser.objects.filter(is_active=True)
                    .exclude(access_scope="easyfly_only")
                    .exclude(role="admin")
                    .exclude(id=staff.id)
                    .order_by("full_name", "id")
                ],
            },
        )

    def post(self, request):
        staff = request.user
        if not isinstance(staff, StaffUser):
            return api_error("Staff authentication required.", error_code="UNAUTHORIZED", http_status=status.HTTP_401_UNAUTHORIZED)

        leave_date = _parse_date(request.data.get("date"))
        leave_type = str(request.data.get("leave_type") or "full_day").strip().lower()
        reason = str(request.data.get("reason") or "").strip()

        if not leave_date:
            return api_error("date is required (YYYY-MM-DD).", error_code="VALIDATION_ERROR")
        if leave_type not in VALID_LEAVE_TYPES:
            return api_error(
                f"leave_type must be one of: {', '.join(sorted(VALID_LEAVE_TYPES))}.",
                error_code="VALIDATION_ERROR",
            )

        row = _upsert_leave(
            staff=staff,
            marked_by=staff,
            leave_date=leave_date,
            leave_type=leave_type,
            reason=reason,
        )
        row = StaffLeave.objects.select_related("staff", "marked_by").get(pk=row.pk)
        return api_success("Leave saved.", _leave_payload(row), http_status=status.HTTP_201_CREATED)

    def delete(self, request):
        staff = request.user
        if not isinstance(staff, StaffUser):
            return api_error("Staff authentication required.", error_code="UNAUTHORIZED", http_status=status.HTTP_401_UNAUTHORIZED)

        leave_date = _parse_date(request.data.get("date") or request.query_params.get("date"))
        if not leave_date:
            return api_error("date is required (YYYY-MM-DD).", error_code="VALIDATION_ERROR")

        deleted, _ = StaffLeave.objects.filter(staff=staff, date=leave_date).delete()
        if not deleted:
            return api_error("Leave entry not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        return api_success("Leave removed.", {"date": leave_date.isoformat()})


class AdminStaffLeaveCreateAPIView(APIView):
    """Admin / ops mark leave on behalf of any staff member."""

    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated, StaffRolePermission]
    allowed_staff_roles = ["admin", "ops_manager"]
    required_modules = ["workload"]

    def post(self, request, staff_id: int):
        actor = request.user if isinstance(request.user, StaffUser) else None
        target = StaffUser.objects.filter(id=staff_id).first()
        if not target:
            return api_error("Staff member not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        leave_date = _parse_date(request.data.get("date"))
        leave_type = str(request.data.get("leave_type") or "full_day").strip().lower()
        reason = str(request.data.get("reason") or "").strip()

        if not leave_date:
            return api_error("date is required (YYYY-MM-DD).", error_code="VALIDATION_ERROR")
        if leave_type not in VALID_LEAVE_TYPES:
            return api_error(
                f"leave_type must be one of: {', '.join(sorted(VALID_LEAVE_TYPES))}.",
                error_code="VALIDATION_ERROR",
            )

        row = _upsert_leave(
            staff=target,
            marked_by=actor,
            leave_date=leave_date,
            leave_type=leave_type,
            reason=reason,
        )
        row = StaffLeave.objects.select_related("staff", "marked_by").get(pk=row.pk)
        return api_success("Leave saved.", _leave_payload(row), http_status=status.HTTP_201_CREATED)

    def delete(self, request, staff_id: int):
        target = StaffUser.objects.filter(id=staff_id).first()
        if not target:
            return api_error("Staff member not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        leave_date = _parse_date(request.data.get("date") or request.query_params.get("date"))
        if not leave_date:
            return api_error("date is required (YYYY-MM-DD).", error_code="VALIDATION_ERROR")

        deleted, _ = StaffLeave.objects.filter(staff=target, date=leave_date).delete()
        if not deleted:
            return api_error("Leave entry not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        return api_success("Leave removed.", {"staff_id": target.id, "date": leave_date.isoformat()})


class AdminStaffLeaveListAPIView(APIView):
    """Calendar leave list for a month (all active staff for admin/ops; self for others)."""

    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated, StaffRolePermission]
    allowed_staff_roles = ["admin", "ops_manager", "case_processor", "reviewer", "support_agent"]

    def get(self, request):
        now = datetime.now().date()
        try:
            month = int(request.query_params.get("month") or now.month)
            year = int(request.query_params.get("year") or now.year)
        except (TypeError, ValueError):
            return api_error("month and year must be integers.", error_code="VALIDATION_ERROR")

        if month < 1 or month > 12 or year < 2000 or year > 2100:
            return api_error("Invalid month or year.", error_code="VALIDATION_ERROR")

        start, end = _month_window(month, year)
        staff_id = request.query_params.get("staff_id")
        qs = StaffLeave.objects.filter(date__gte=start, date__lte=end).select_related("staff", "marked_by")
        if staff_id:
            try:
                qs = qs.filter(staff_id=int(staff_id))
            except (TypeError, ValueError):
                return api_error("staff_id must be an integer.", error_code="VALIDATION_ERROR")

        # Non-admin/ops only see their own leave on this shared endpoint.
        actor = request.user if isinstance(request.user, StaffUser) else None
        if actor and actor.role not in {"admin", "ops_manager"}:
            qs = qs.filter(staff_id=actor.id)

        # Calendar is for operational staff only — never list System Admin / admin accounts.
        qs = qs.exclude(staff__role="admin")
        rows = qs.order_by("date", "staff_id")
        staff_rows = (
            StaffUser.objects.filter(is_active=True)
            .exclude(access_scope="easyfly_only")
            .exclude(role="admin")
            .order_by("full_name", "id")
        )
        if actor and actor.role not in {"admin", "ops_manager"}:
            staff_rows = staff_rows.filter(id=actor.id)

        return api_success(
            "Leave calendar loaded.",
            {
                "month": month,
                "year": year,
                "start": start.isoformat(),
                "end": end.isoformat(),
                "staff": [
                    {
                        "id": s.id,
                        "name": s.full_name,
                        "role": s.role,
                        "role_label": s.get_role_display(),
                    }
                    for s in staff_rows
                ],
                "entries": [_leave_payload(row) for row in rows],
            },
        )
