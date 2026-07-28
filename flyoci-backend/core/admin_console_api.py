"""

Admin console APIs: roles overview, permissions, notification preferences.

"""



import re



from django.db import transaction

from django.db.models import Count

from django.utils.text import slugify

from rest_framework import status

from rest_framework.response import Response

from rest_framework.views import APIView



from core.admin_console_config import (

    CONSOLE_MODULES,

    DEFAULT_ROLE_PERMISSIONS,

    NOTIFICATION_MODULES,

    ROLE_DESCRIPTIONS,

    ROLE_LABELS,

    STAFF_ROLES,

    default_notification_prefs_for_role,

    role_can_access_module,

)

from core.auth import StaffJWTAuthentication, StaffRolePermission

from core.models import (

    ConsolePermissionModule,

    ConsoleRoleDefinition,

    RoleModulePermission,

    StaffModulePermission,

    StaffNotificationPreference,

    StaffUser,

)





def _api_success(message: str, data=None, http_status=status.HTTP_200_OK):

    return Response({"status": "success", "message": message, "data": data}, status=http_status)





def _api_error(message, error_code="VALIDATION_ERROR", http_status=status.HTTP_400_BAD_REQUEST):

    return Response(

        {"status": "error", "message": message, "error": {"code": error_code, "message": message}},

        status=http_status,

    )





def _normalize_slug(value: str) -> str:

    raw = (value or "").strip().lower()

    slug = slugify(raw, allow_unicode=False).replace("-", "_")

    return re.sub(r"[^a-z0-9_]", "", slug)[:50]





def _ensure_default_roles_seeded():

    if ConsoleRoleDefinition.objects.exists():

        return

    rows = []

    for role in STAFF_ROLES:

        rows.append(

            ConsoleRoleDefinition(

                slug=role,

                label=ROLE_LABELS.get(role, role),

                description=ROLE_DESCRIPTIONS.get(role, ""),

                is_system=True,

            )

        )

    ConsoleRoleDefinition.objects.bulk_create(rows, ignore_conflicts=True)





def _ensure_default_modules_seeded():
    """Create any missing system modules; update labels for existing keys."""
    existing = {m.key: m for m in ConsolePermissionModule.objects.all()}
    to_create = []
    for item in CONSOLE_MODULES:
        key = item["key"]
        label = item["label"]
        if key in existing:
            row = existing[key]
            if row.label != label or not row.is_active:
                row.label = label
                row.is_active = True
                row.save(update_fields=["label", "is_active"])
            continue
        to_create.append(ConsolePermissionModule(key=key, label=label, is_active=True))
    if to_create:
        ConsolePermissionModule.objects.bulk_create(to_create, ignore_conflicts=True)


def _ensure_default_permissions_seeded():
    """Seed role×module rows for system defaults; fill gaps for newly added modules."""
    existing = {
        (row.role, row.module_key)
        for row in RoleModulePermission.objects.all().only("role", "module_key")
    }
    rows = []
    for role, modules in DEFAULT_ROLE_PERMISSIONS.items():
        for module_key, allowed in modules.items():
            if (role, module_key) in existing:
                continue
            rows.append(RoleModulePermission(role=role, module_key=module_key, allowed=allowed))
    if rows:
        RoleModulePermission.objects.bulk_create(rows, ignore_conflicts=True)

    # Ensure custom roles also get rows for newly added modules (default denied).
    module_keys = {m["key"] for m in CONSOLE_MODULES}
    custom_roles = list(ConsoleRoleDefinition.objects.values_list("slug", flat=True))
    extra = []
    for role in custom_roles:
        defaults = DEFAULT_ROLE_PERMISSIONS.get(role) or {}
        for module_key in module_keys:
            if (role, module_key) in existing:
                continue
            if any(r.role == role and r.module_key == module_key for r in rows):
                continue
            extra.append(
                RoleModulePermission(
                    role=role,
                    module_key=module_key,
                    allowed=bool(defaults.get(module_key, False)),
                )
            )
    if extra:
        RoleModulePermission.objects.bulk_create(extra, ignore_conflicts=True)


def _active_modules() -> list[dict]:

    _ensure_default_modules_seeded()

    return [
        {"key": m.key, "label": m.label}
        for m in ConsolePermissionModule.objects.filter(is_active=True).order_by("label")
    ]





def _role_label_map() -> dict[str, str]:
    _ensure_default_roles_seeded()
    labels = dict(ROLE_LABELS)
    for row in ConsoleRoleDefinition.objects.all():
        labels[row.slug] = row.label
    return labels


def _permissions_matrix() -> dict[str, dict[str, bool]]:
    _ensure_default_permissions_seeded()
    _ensure_default_roles_seeded()
    module_keys = {m["key"] for m in _active_modules()}
    role_slugs = list(ConsoleRoleDefinition.objects.values_list("slug", flat=True))
    matrix = {role: {k: False for k in module_keys} for role in role_slugs}
    for row in RoleModulePermission.objects.all():
        if row.role in matrix and row.module_key in module_keys:
            matrix[row.role][row.module_key] = bool(row.allowed)
    return matrix





def _role_defaults_for_staff(staff: StaffUser) -> dict[str, bool]:

    matrix = _permissions_matrix()

    modules = _active_modules()

    role_key = (staff.role or "").strip().lower()

    return {

        m["key"]: role_can_access_module(role_key, m["key"], matrix)

        for m in modules

    }





def _get_staff_module_permissions(staff: StaffUser) -> dict[str, bool]:

    defaults = _role_defaults_for_staff(staff)

    overrides = {

        row.module_key: bool(row.allowed)

        for row in StaffModulePermission.objects.filter(staff_user=staff)

    }

    merged = {**defaults}

    for key, value in overrides.items():

        if key in merged:

            merged[key] = value

    return merged





def staff_can_access_module(staff: StaffUser, module_key: str) -> bool:

    perms = _get_staff_module_permissions(staff)

    key = (module_key or "").strip().lower()

    return bool(perms.get(key, False))





def _get_staff_notification_prefs(staff: StaffUser) -> dict[str, bool]:

    record = StaffNotificationPreference.objects.filter(staff_user=staff).first()

    if record and isinstance(record.modules, dict) and record.modules:

        defaults = default_notification_prefs_for_role(staff.role)

        from core.admin_console_crud import active_notification_modules

        mod_list = active_notification_modules()
        merged = {m["key"]: bool(defaults.get(m["key"], False)) for m in mod_list}

        for key, value in record.modules.items():

            if key in merged:

                merged[key] = bool(value)

        return merged

    return default_notification_prefs_for_role(staff.role)





class AdminRolesOverviewAPIView(APIView):

    authentication_classes = [StaffJWTAuthentication]

    permission_classes = [StaffRolePermission]

    allowed_staff_roles = ["admin", "ops_manager"]
    required_module = "roles"



    def get(self, request):

        _ensure_default_roles_seeded()

        counts = {

            row["role"]: row["count"]

            for row in StaffUser.objects.filter(is_active=True).values("role").annotate(count=Count("id"))

        }

        roles = [

            {

                "id": r.slug,

                "label": r.label,

                "description": r.description,

                "is_system": r.is_system,

                "active_staff_count": counts.get(r.slug, 0),

            }

            for r in ConsoleRoleDefinition.objects.all().order_by("label")

        ]

        return _api_success("Roles fetched successfully.", {"roles": roles})



    def post(self, request):

        if getattr(request.user, "role", "") != "admin":

            return _api_error("Only admin can create roles.", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)



        label = (request.data.get("label") or "").strip()

        if not label:

            return _api_error("label is required.")



        slug = _normalize_slug(request.data.get("slug") or label)

        if not slug:

            return _api_error("Could not derive a valid role id from label.")



        if ConsoleRoleDefinition.objects.filter(slug=slug).exists():

            return _api_error("A role with this id already exists.", error_code="DUPLICATE")



        description = (request.data.get("description") or "").strip()

        role = ConsoleRoleDefinition.objects.create(

            slug=slug,

            label=label,

            description=description,

            is_system=False,

        )



        _ensure_default_permissions_seeded()

        module_keys = [m["key"] for m in _active_modules()]

        RoleModulePermission.objects.bulk_create(

            [

                RoleModulePermission(role=slug, module_key=key, allowed=False)

                for key in module_keys

            ],

            ignore_conflicts=True,

        )



        return _api_success(

            "Role created successfully.",

            {

                "role": {

                    "id": role.slug,

                    "label": role.label,

                    "description": role.description,

                    "is_system": role.is_system,

                    "active_staff_count": 0,

                }

            },

            http_status=status.HTTP_201_CREATED,

        )





class AdminPermissionsMatrixAPIView(APIView):

    authentication_classes = [StaffJWTAuthentication]

    permission_classes = [StaffRolePermission]

    allowed_staff_roles = ["admin", "ops_manager"]
    required_module = "permissions"



    def get(self, request):

        _ensure_default_roles_seeded()

        _ensure_default_modules_seeded()



        staff_list = [

            {

                "id": s.id,

                "name": s.full_name or s.email,

                "email": s.email,

                "role": s.role,

                "role_label": _role_label_map().get(s.role, s.role),

            }

            for s in StaffUser.objects.filter(is_active=True).order_by("full_name", "email")

        ]



        modules = _active_modules()

        staff_id_raw = request.query_params.get("staff_id")
        role_id_raw = (request.query_params.get("role_id") or "").strip().lower()

        selected_staff = None
        selected_role = None
        permissions: dict[str, bool] = {}
        role_defaults: dict[str, bool] = {}

        if role_id_raw:
            _ensure_default_roles_seeded()
            role_def = ConsoleRoleDefinition.objects.filter(slug=role_id_raw).first()
            if not role_def:
                return _api_error("Role not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
            matrix = _permissions_matrix()
            permissions = dict(matrix.get(role_id_raw, {}))
            role_defaults = dict(permissions)
            selected_role = {
                "id": role_def.slug,
                "label": role_def.label,
                "description": role_def.description,
                "is_system": role_def.is_system,
            }
        elif staff_id_raw:

            try:

                staff_id = int(staff_id_raw)

            except (TypeError, ValueError):

                return _api_error("staff_id must be a number.")

            staff = StaffUser.objects.filter(id=staff_id, is_active=True).first()

            if not staff:

                return _api_error("Staff user not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

            selected_staff = {

                "id": staff.id,

                "name": staff.full_name or staff.email,

                "email": staff.email,

                "role": staff.role,

                "role_label": _role_label_map().get(staff.role, staff.role),

            }

            permissions = _get_staff_module_permissions(staff)
            role_defaults = _role_defaults_for_staff(staff)



        module_rows = [

            {

                "module_key": m["key"],

                "module": m["label"],

                "allowed": permissions.get(m["key"], False),

                "role_default": role_defaults.get(m["key"], False) if selected_staff else None,

            }

            for m in modules

        ]



        permission_catalog = [
            {
                "key": m.key,
                "label": m.label,
                "is_system": m.key in {x["key"] for x in CONSOLE_MODULES},
            }
            for m in ConsolePermissionModule.objects.filter(is_active=True).order_by("label")
        ]

        return _api_success(

            "Permissions fetched successfully.",

            {

                "modules": modules,

                "permission_catalog": permission_catalog,

                "staff": staff_list,
                "roles": [
                    {
                        "id": r.slug,
                        "label": r.label,
                        "description": r.description,
                        "is_system": r.is_system,
                    }
                    for r in ConsoleRoleDefinition.objects.all().order_by("label")
                ],
                "selected_staff": selected_staff,
                "selected_role": selected_role,
                "permissions": permissions,
                "module_rows": module_rows,
                "role_defaults": role_defaults,
            },

        )



    def post(self, request):

        """Add a new permission module (stored in DB)."""

        if getattr(request.user, "role", "") != "admin":

            return _api_error("Only admin can add permissions.", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)



        label = (request.data.get("label") or "").strip()

        if not label:

            return _api_error("label is required.")



        key = _normalize_slug(request.data.get("key") or label)

        if not key:

            return _api_error("Could not derive a valid permission key from label.")



        if ConsolePermissionModule.objects.filter(key=key).exists():

            return _api_error("A permission with this key already exists.", error_code="DUPLICATE")



        mod = ConsolePermissionModule.objects.create(key=key, label=label, is_active=True)



        _ensure_default_roles_seeded()

        for role_def in ConsoleRoleDefinition.objects.all():

            RoleModulePermission.objects.get_or_create(

                role=role_def.slug,

                module_key=key,

                defaults={"allowed": False},

            )



        return _api_success(

            "Permission module created.",

            {"module": {"key": mod.key, "label": mod.label}},

            http_status=status.HTTP_201_CREATED,

        )



    def patch(self, request):

        """Save per-staff module checkboxes."""

        if getattr(request.user, "role", "") != "admin":

            return _api_error("Only admin can update permissions.", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)



        staff_id = request.data.get("staff_id")
        role_id = (request.data.get("role_id") or "").strip().lower()
        perms = request.data.get("permissions")

        if staff_id is None and not role_id:
            return _api_error("staff_id or role_id is required.")
        if not isinstance(perms, dict):
            return _api_error("permissions object is required.")

        valid_keys = {m["key"] for m in _active_modules()}

        if role_id:
            actor_role = str(getattr(request.user, "role", "") or "").strip().lower()
            if role_id == actor_role:
                return _api_error(
                    "You cannot change permissions for your own role.",
                    error_code="FORBIDDEN",
                    http_status=status.HTTP_403_FORBIDDEN,
                )
            _ensure_default_roles_seeded()
            role_def = ConsoleRoleDefinition.objects.filter(slug=role_id).first()
            if not role_def:
                return _api_error("Role not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
            with transaction.atomic():
                for module_key, allowed in perms.items():
                    if module_key not in valid_keys:
                        continue
                    RoleModulePermission.objects.update_or_create(
                        role=role_id,
                        module_key=module_key,
                        defaults={"allowed": bool(allowed)},
                    )
            matrix = _permissions_matrix()
            permissions = dict(matrix.get(role_id, {}))
            role_defaults = dict(permissions)
            modules = _active_modules()
            module_rows = [
                {
                    "module_key": m["key"],
                    "module": m["label"],
                    "allowed": permissions.get(m["key"], False),
                    "role_default": role_defaults.get(m["key"], False),
                }
                for m in modules
            ]
            return _api_success(
                "Role permissions saved successfully.",
                {
                    "modules": modules,
                    "selected_role": {
                        "id": role_def.slug,
                        "label": role_def.label,
                        "description": role_def.description,
                        "is_system": role_def.is_system,
                    },
                    "permissions": permissions,
                    "module_rows": module_rows,
                    "role_defaults": role_defaults,
                },
            )

        try:
            staff_id = int(staff_id)
        except (TypeError, ValueError):
            return _api_error("staff_id must be a number.")

        actor_id = getattr(request.user, "id", None)
        if actor_id is not None and int(actor_id) == staff_id:
            return _api_error(
                "You cannot change your own permissions.",
                error_code="FORBIDDEN",
                http_status=status.HTTP_403_FORBIDDEN,
            )

        staff = StaffUser.objects.filter(id=staff_id, is_active=True).first()
        if not staff:
            return _api_error("Staff user not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        with transaction.atomic():
            for module_key, allowed in perms.items():
                if module_key not in valid_keys:
                    continue
                StaffModulePermission.objects.update_or_create(
                    staff_user=staff,
                    module_key=module_key,
                    defaults={"allowed": bool(allowed)},
                )

        permissions = _get_staff_module_permissions(staff)
        role_defaults = _role_defaults_for_staff(staff)
        modules = _active_modules()
        module_rows = [
            {
                "module_key": m["key"],
                "module": m["label"],
                "allowed": permissions.get(m["key"], False),
                "role_default": role_defaults.get(m["key"], False),
            }
            for m in modules
        ]
        selected_staff = {
            "id": staff.id,
            "name": staff.full_name or staff.email,
            "email": staff.email,
            "role": staff.role,
            "role_label": _role_label_map().get(staff.role, staff.role),
        }
        return _api_success(
            "Permissions saved successfully.",
            {
                "modules": modules,
                "selected_staff": selected_staff,
                "permissions": permissions,
                "module_rows": module_rows,
                "role_defaults": role_defaults,
            },
        )





class AdminNotificationPreferencesAPIView(APIView):

    authentication_classes = [StaffJWTAuthentication]

    permission_classes = [StaffRolePermission]

    # Any authenticated staff may read/update their own notification prefs.
    allowed_staff_roles = []



    def get(self, request):

        staff = request.user

        if not isinstance(staff, StaffUser):

            return _api_error("Unauthorized.", error_code="UNAUTHORIZED", http_status=status.HTTP_401_UNAUTHORIZED)



        from core.admin_console_crud import active_notification_modules

        prefs = _get_staff_notification_prefs(staff)

        modules = [

            {

                **mod,

                "enabled": prefs.get(mod["key"], False),

            }

            for mod in active_notification_modules()

        ]

        return _api_success(

            "Notification preferences fetched successfully.",

            {

                "modules": modules,

                "preferences": prefs,

                "role": staff.role,

                "role_defaults": default_notification_prefs_for_role(staff.role),

            },

        )



    def patch(self, request):

        staff = request.user

        if not isinstance(staff, StaffUser):

            return _api_error("Unauthorized.", error_code="UNAUTHORIZED", http_status=status.HTTP_401_UNAUTHORIZED)



        incoming = request.data.get("preferences") or request.data.get("modules")

        if not isinstance(incoming, dict):

            return _api_error("preferences object is required.")



        from core.admin_console_crud import active_notification_modules

        valid_keys = {m["key"] for m in active_notification_modules()}

        cleaned = {}

        for key, value in incoming.items():

            if key in valid_keys:

                cleaned[key] = bool(value)



        record, _ = StaffNotificationPreference.objects.get_or_create(staff_user=staff, defaults={"modules": {}})

        merged = _get_staff_notification_prefs(staff)

        merged.update(cleaned)

        record.modules = merged

        record.save(update_fields=["modules", "updated_at"])



        return self.get(request)


class AdminMyPermissionsAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    # Any authenticated staff (including custom roles) must load their own module map.
    allowed_staff_roles = []

    def get(self, request):
        staff = request.user
        if not isinstance(staff, StaffUser):
            return _api_error("Unauthorized.", error_code="UNAUTHORIZED", http_status=status.HTTP_401_UNAUTHORIZED)
        permissions = _get_staff_module_permissions(staff)
        modules = _active_modules()
        return _api_success(
            "Module permissions fetched.",
            {
                "staff_id": staff.id,
                "role": staff.role,
                "permissions": permissions,
                "modules": modules,
            },
        )


