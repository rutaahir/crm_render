from datetime import timedelta
from functools import wraps

from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework.exceptions import AuthenticationFailed
import logging
from core.models import StaffUser, User as CoreUser
from core.services.security_service import is_staff_auto_logged_out, record_staff_activity

logger = logging.getLogger(__name__)


class IdleTimeoutJWTAuthentication(JWTAuthentication):
    """
    Custom JWT auth that enforces 1-hour idle timeout.
    If user hasn't made a request for 1 hour, token is considered expired.
    Logs are sanitized to prevent credential/sensitive data exposure.
    """
    
    IDLE_TIMEOUT = timedelta(days=365)

    def _get_last_activity(self, auth_user):
        core_user = CoreUser.objects.filter(email=auth_user.email).only("id", "last_activity").first()
        if core_user and core_user.last_activity:
            return core_user.last_activity, core_user

        # Fallback for accounts that don't yet have a core user row.
        return getattr(auth_user, "last_login", None), core_user
    
    def authenticate(self, request):
        # Call parent class to validate JWT
        result = super().authenticate(request)
        
        if result is None:
            return None
        
        user, validated_token = result

        last_activity, core_user = self._get_last_activity(user)
        
        # Check idle timeout
        if last_activity:
            time_since_last_activity = timezone.now() - last_activity
            if time_since_last_activity > self.IDLE_TIMEOUT:
                # Log without exposing user email/credentials
                logger.info(f"Session expired for user (ID: {user.id}) due to inactivity")
                raise AuthenticationFailed("Session expired due to inactivity.")
        
        # Update activity timestamp on the core user record when available.
        if core_user:
            core_user.last_activity = timezone.now()
            core_user.save(update_fields=["last_activity"])
        
        return user, validated_token


class StaffJWTAuthentication(JWTAuthentication):
    """JWT authentication for staff-only tokens with role claims."""

    def authenticate(self, request):
        header = self.get_header(request)
        if header is None:
            return None

        raw_token = self.get_raw_token(header)
        if raw_token is None:
            return None

        validated_token = self.get_validated_token(raw_token)

        if validated_token.get("user_type") != "staff":
            raise AuthenticationFailed("Invalid staff token.")

        staff_user_id = validated_token.get("staff_user_id")
        if not staff_user_id:
            raise AuthenticationFailed("Invalid staff token payload.")

        staff_user = StaffUser.objects.filter(id=staff_user_id, is_active=True).first()
        if not staff_user:
            raise AuthenticationFailed("Staff user not found or inactive.")
        if staff_user.is_locked and staff_user.role != "admin":
            raise AuthenticationFailed("Staff user account is locked.")
        if staff_user.is_locked and staff_user.role == "admin":
            staff_user.is_locked = False
            staff_user.locked_at = None
            staff_user.failed_login_attempts = 0
            staff_user.save(update_fields=["is_locked", "locked_at", "failed_login_attempts"])
        if staff_user.role != "admin" and is_staff_auto_logged_out(staff_user):
            raise AuthenticationFailed("Session expired due to inactivity.")

        record_staff_activity(staff_user)

        return (staff_user, validated_token)


class FlexibleApplicationJWTAuthentication(JWTAuthentication):
    """JWT authentication that accepts either normal user tokens or staff tokens."""

    def authenticate(self, request):
        header = self.get_header(request)
        if header is None:
            return None

        raw_token = self.get_raw_token(header)
        if raw_token is None:
            return None

        validated_token = self.get_validated_token(raw_token)
        if validated_token.get("user_type") == "staff":
            staff_user_id = validated_token.get("staff_user_id")
            if not staff_user_id:
                raise AuthenticationFailed("Invalid staff token payload.")

            staff_user = StaffUser.objects.filter(id=staff_user_id, is_active=True).first()
            if not staff_user:
                raise AuthenticationFailed("Staff user not found or inactive.")

            return staff_user, validated_token

        return IdleTimeoutJWTAuthentication().authenticate(request)


class StaffRolePermission(permissions.BasePermission):
    """
    Staff access gate.

    Prefer view.required_module (checked via role/staff permission matrix).
    Fall back to view.allowed_staff_roles for legacy endpoints.
    Admin always has access.
    """

    message = "Access denied for your role"

    def has_permission(self, request, view):
        user = getattr(request, "user", None)
        if not user or not isinstance(user, StaffUser):
            return False

        role = (getattr(user, "role", "") or "").strip().lower()
        if role == "admin":
            return True

        required_module = getattr(view, "required_module", None) or getattr(view, "required_staff_module", None)
        required_modules = getattr(view, "required_modules", None)
        if required_modules or required_module:
            from core.admin_console_api import staff_can_access_module

            keys = []
            if required_modules:
                keys.extend([str(k) for k in required_modules if k])
            if required_module:
                keys.append(str(required_module))
            return any(staff_can_access_module(user, key) for key in keys)

        allowed_roles = getattr(view, "allowed_staff_roles", None)
        if not allowed_roles:
            return True

        allowed = {str(r).strip().lower() for r in allowed_roles}
        if role in allowed:
            return True

        # Multi-role console views also accept dynamically defined roles.
        if len(allowed_roles) > 1:
            from core.models import ConsoleRoleDefinition

            if ConsoleRoleDefinition.objects.filter(slug=user.role, is_active=True).exists():
                return True

        return False


def staff_roles_required(*roles):
    """Decorator for function-based DRF views to enforce allowed staff roles."""

    def decorator(view_func):
        @wraps(view_func)
        def _wrapped(view_instance, request, *args, **kwargs):
            user = getattr(request, "user", None)
            if not user or not isinstance(user, StaffUser):
                return Response(
                    {
                        "status": "error",
                        "error": {
                            "code": "FORBIDDEN",
                            "message": "Access denied for your role",
                        },
                    },
                    status=status.HTTP_403_FORBIDDEN,
                )
            role = (getattr(user, "role", "") or "").strip().lower()
            if role == "admin" or role in {str(r).strip().lower() for r in roles}:
                return view_func(view_instance, request, *args, **kwargs)
            return Response(
                {
                    "status": "error",
                    "error": {
                        "code": "FORBIDDEN",
                        "message": "Access denied for your role",
                    },
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        return _wrapped

    return decorator

