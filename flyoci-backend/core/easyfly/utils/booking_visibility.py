from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

FULL_ACCESS_ROLES = {"admin", "ops_manager"}
STAFF_ROLES = {"case_processor", "support_agent"}
READ_ONLY_ROLES = {"reviewer"}


def get_bookings_for_user(user, qs):
    role = getattr(user, "role", None)

    if role in FULL_ACCESS_ROLES:
        return qs

    if role in READ_ONLY_ROLES:
        return qs

    if role in STAFF_ROLES:
        return _staff_visible(user, qs)

    return qs.none()


def _staff_visible(user, qs):
    now = timezone.now().date()
    in_72 = now + timedelta(days=3)

    return qs.filter(
        Q(created_by_staff_id=user.id)
        | Q(amount_due__gt=0)
        | Q(schedule_change__in=["minor", "major"])
        | Q(docs_passport=False)
        | Q(docs_invoice=False)
        | Q(dep_date__gte=now, dep_date__lte=in_72)
        | Q(return_date__gte=now, return_date__lte=in_72)
        | Q(refund_status__in=["pending", "credit_note"])
    ).distinct()


def build_permissions(user):
    role = getattr(user, "role", "")
    scope = getattr(user, "access_scope", "all")
    return {
        "can_view_all_bookings": role in {"admin", "ops_manager", "reviewer"},
        "can_create_booking": role in {"admin", "ops_manager", "case_processor", "support_agent"},
        "can_edit_booking": role in {"admin", "ops_manager"},
        "can_delete_booking": role == "admin",
        "can_edit_revenue": role in {"admin", "ops_manager"},
        "can_view_revenue": role in {"admin", "ops_manager"} or scope == "easyfly_only",
        "can_verify_payment": role in {"admin", "ops_manager"},
        "can_override_ai": role == "admin",
        "can_export_data": role == "admin",
        "is_read_only": role == "reviewer",
        "is_staff": role in {"case_processor", "support_agent"},
    }
