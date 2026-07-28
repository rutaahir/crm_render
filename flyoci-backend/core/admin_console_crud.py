"""
Admin console CRUD: role/permission/notification module detail APIs.
"""

from rest_framework import status
from rest_framework.views import APIView

from core.admin_console_config import CONSOLE_MODULES, NOTIFICATION_MODULES, ROLE_LABELS
from core.admin_console_api import (
    _active_modules,
    _api_error,
    _api_success,
    _ensure_default_modules_seeded,
    _ensure_default_roles_seeded,
    _normalize_slug,
)
from core.auth import StaffJWTAuthentication, StaffRolePermission
from core.models import (
    ConsoleNotificationModule,
    ConsolePermissionModule,
    ConsoleRoleDefinition,
    RoleModulePermission,
    StaffModulePermission,
    StaffUser,
)

SYSTEM_PERMISSION_KEYS = {m["key"] for m in CONSOLE_MODULES}
SYSTEM_NOTIFICATION_KEYS = {m["key"] for m in NOTIFICATION_MODULES}


def _admin_only(request):
    return getattr(request.user, "role", "") == "admin"


def _ensure_default_notification_modules_seeded():
    if ConsoleNotificationModule.objects.exists():
        return
    rows = []
    for mod in NOTIFICATION_MODULES:
        rows.append(
            ConsoleNotificationModule(
                key=mod["key"],
                label=mod["label"],
                description=mod.get("description") or "",
                is_active=True,
                is_system=True,
                admin_default_enabled=mod["key"] != "system",
                alert_types=list(mod.get("alert_types") or []),
            )
        )
    ConsoleNotificationModule.objects.bulk_create(rows, ignore_conflicts=True)


def _notification_module_payload(mod: ConsoleNotificationModule) -> dict:
    return {
        "key": mod.key,
        "label": mod.label,
        "description": mod.description,
        "is_system": mod.is_system,
        "is_active": mod.is_active,
        "admin_default_enabled": mod.admin_default_enabled,
        "alert_types": mod.alert_types or [],
    }


def active_notification_modules() -> list[dict]:
    _ensure_default_notification_modules_seeded()
    return [
        _notification_module_payload(m)
        for m in ConsoleNotificationModule.objects.filter(is_active=True).order_by("label")
    ]


class AdminRoleDetailAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_module = "roles"

    def patch(self, request, role_slug):
        if not _admin_only(request):
            return _api_error("Only admin can update roles.", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

        role = ConsoleRoleDefinition.objects.filter(slug=role_slug).first()
        if not role:
            return _api_error("Role not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        actor_role = str(getattr(request.user, "role", "") or "").strip().lower()
        if str(role.slug or "").strip().lower() == actor_role:
            return _api_error(
                "You cannot edit your own role.",
                error_code="FORBIDDEN",
                http_status=status.HTTP_403_FORBIDDEN,
            )

        label = request.data.get("label")
        if label is not None:
            label = str(label).strip()
            if not label:
                return _api_error("label cannot be empty.")
            role.label = label

        if "description" in request.data:
            role.description = str(request.data.get("description") or "").strip()

        role.save(update_fields=["label", "description", "updated_at"])

        count = StaffUser.objects.filter(is_active=True, role=role.slug).count()
        return _api_success(
            "Role updated.",
            {
                "role": {
                    "id": role.slug,
                    "label": role.label,
                    "description": role.description,
                    "is_system": role.is_system,
                    "active_staff_count": count,
                }
            },
        )

    def delete(self, request, role_slug):
        if not _admin_only(request):
            return _api_error("Only admin can delete roles.", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

        role = ConsoleRoleDefinition.objects.filter(slug=role_slug).first()
        if not role:
            return _api_error("Role not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        actor_role = str(getattr(request.user, "role", "") or "").strip().lower()
        if str(role.slug or "").strip().lower() == actor_role:
            return _api_error(
                "You cannot delete your own role.",
                error_code="FORBIDDEN",
                http_status=status.HTTP_403_FORBIDDEN,
            )
        if role.is_system:
            return _api_error("System roles cannot be deleted.", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

        staff_count = StaffUser.objects.filter(role=role.slug).count()
        if staff_count > 0:
            return _api_error(
                f"Cannot delete role: {staff_count} staff user(s) still assigned.",
                error_code="IN_USE",
            )

        RoleModulePermission.objects.filter(role=role.slug).delete()
        role.delete()
        return _api_success("Role deleted.", {"id": role_slug})


class AdminPermissionModuleDetailAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_module = "permissions"

    def patch(self, request, module_key):
        if not _admin_only(request):
            return _api_error("Only admin can update permissions.", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

        _ensure_default_modules_seeded()
        mod = ConsolePermissionModule.objects.filter(key=module_key).first()
        if not mod:
            return _api_error("Permission module not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        label = request.data.get("label")
        if label is not None:
            label = str(label).strip()
            if not label:
                return _api_error("label cannot be empty.")
            mod.label = label
            mod.save(update_fields=["label", "updated_at"])

        return _api_success(
            "Permission module updated.",
            {
                "module": {
                    "key": mod.key,
                    "label": mod.label,
                    "is_system": mod.key in SYSTEM_PERMISSION_KEYS,
                }
            },
        )

    def delete(self, request, module_key):
        if not _admin_only(request):
            return _api_error("Only admin can delete permissions.", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

        mod = ConsolePermissionModule.objects.filter(key=module_key).first()
        if not mod:
            return _api_error("Permission module not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        if mod.key in SYSTEM_PERMISSION_KEYS:
            return _api_error("System permission modules cannot be deleted.", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

        mod.is_active = False
        mod.save(update_fields=["is_active", "updated_at"])
        StaffModulePermission.objects.filter(module_key=mod.key).delete()
        return _api_success("Permission module removed.", {"key": mod.key})


class AdminNotificationModulesAPIView(APIView):
    """Admin notification category management (no activity feed)."""

    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_module = "notifications"

    def get(self, request):
        _ensure_default_notification_modules_seeded()
        modules = [
            _notification_module_payload(m)
            for m in ConsoleNotificationModule.objects.all().order_by("label")
        ]
        return _api_success("Notification modules fetched.", {"modules": modules})

    def post(self, request):
        if not _admin_only(request):
            return _api_error("Only admin can add notification modules.", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

        label = (request.data.get("label") or "").strip()
        if not label:
            return _api_error("label is required.")

        key = _normalize_slug(request.data.get("key") or label)
        if not key:
            return _api_error("Could not derive a valid key from label.")
        if ConsoleNotificationModule.objects.filter(key=key).exists():
            return _api_error("Notification module already exists.", error_code="DUPLICATE")

        description = (request.data.get("description") or "").strip()
        admin_default = bool(request.data.get("admin_default_enabled", True))
        mod = ConsoleNotificationModule.objects.create(
            key=key,
            label=label,
            description=description,
            is_active=True,
            is_system=False,
            admin_default_enabled=admin_default,
            alert_types=list(request.data.get("alert_types") or []),
        )
        return _api_success(
            "Notification module created.",
            {"module": _notification_module_payload(mod)},
            http_status=status.HTTP_201_CREATED,
        )


class AdminNotificationModuleDetailAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_module = "notifications"

    def patch(self, request, module_key):
        if not _admin_only(request):
            return _api_error("Only admin can update notification modules.", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

        mod = ConsoleNotificationModule.objects.filter(key=module_key).first()
        if not mod:
            return _api_error("Notification module not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        if "label" in request.data:
            label = str(request.data.get("label") or "").strip()
            if not label:
                return _api_error("label cannot be empty.")
            mod.label = label
        if "description" in request.data:
            mod.description = str(request.data.get("description") or "").strip()
        if "admin_default_enabled" in request.data:
            mod.admin_default_enabled = bool(request.data.get("admin_default_enabled"))

        mod.save()
        return _api_success("Notification module updated.", {"module": _notification_module_payload(mod)})

    def delete(self, request, module_key):
        if not _admin_only(request):
            return _api_error("Only admin can delete notification modules.", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

        mod = ConsoleNotificationModule.objects.filter(key=module_key).first()
        if not mod:
            return _api_error("Notification module not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        if mod.is_system:
            return _api_error("System notification modules cannot be deleted.", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)

        mod.is_active = False
        mod.save(update_fields=["is_active", "updated_at"])
        return _api_success("Notification module removed.", {"key": mod.key})
