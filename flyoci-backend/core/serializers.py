import re
import secrets

from pathlib import Path

from django.utils import timezone

from django.contrib.auth.models import User as AuthUser
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from core.utils.alert_formatters import format_alert_message, format_notification_message, get_alert_type_label
from core.models import (
    AdminAlert,
    Application,
    AuditFinding,
    AuditReport,
    CookieConsent,
    EasyFlyBooking,
    EasyFlyPassenger,
    EasyFlyPaymentLedger,
    EasyFlyStaffRevenueEntry,
    Document,
    FeePlan,
    Order,
    Service,
    StaffUser,
    SupportTicket,
    Task,
    Testimonial,
    User,
)
from core.encryption import decrypt_text_aes256
from core.utils.customer_name import resolve_application_customer_name
from core.utils.task_display import format_task_description_for_display, resolve_task_type_label


class RegisterSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, min_length=8, required=False, allow_blank=True)
    first_name = serializers.CharField(required=False, allow_blank=True)
    last_name = serializers.CharField(required=False, allow_blank=True)
    phone_number = serializers.CharField(required=False, allow_blank=True)
    country = serializers.CharField(required=False, allow_blank=True)

    def validate_email(self, value):
        # Case-sensitive email check
        if AuthUser.objects.filter(email=value).exists():
            raise serializers.ValidationError("Email is already registered.")
        return value

    def validate_password(self, value):
        if not value:
            return value
        validate_password(value)
        return value

    def create(self, validated_data):
        email = validated_data["email"]
        base_username = email.split("@")[0]
        username = base_username
        suffix = 1
        while AuthUser.objects.filter(username=username).exists():
            username = f"{base_username}{suffix}"
            suffix += 1

        password = validated_data.get("password") or f"{secrets.token_urlsafe(24)}Aa1!"

        auth_user = AuthUser.objects.create_user(
            username=username,
            email=email,
            password=password,
            first_name=validated_data.get("first_name", ""),
            last_name=validated_data.get("last_name", ""),
        )

        core_user, _ = User.objects.get_or_create(
            email=email,
            defaults={
                "first_name": validated_data.get("first_name", ""),
                "last_name": validated_data.get("last_name", ""),
                "phone_number": validated_data.get("phone_number", ""),
                "country": validated_data.get("country", ""),
            },
        )

        return {"auth_user": auth_user, "core_user": core_user}


class StaffAdminLoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate_username(self, value):
        return value.strip().lower()


class StaffUserPublicSerializer(serializers.ModelSerializer):
    class Meta:
        model = StaffUser
        fields = [
            "id",
            "full_name",
            "username",
            "email",
            "phone",
            "role",
            "access_scope",
            "is_active",
            "created_at",
            "last_login",
            "last_activity",
            "failed_login_attempts",
            "is_locked",
            "locked_at",
        ]


def _validate_staff_role_slug(value: str) -> str:
    from core.models import ConsoleRoleDefinition

    normalized = (value or "").strip().lower()
    if not normalized:
        raise serializers.ValidationError("Role is required.")
    if ConsoleRoleDefinition.objects.filter(slug=normalized).exists():
        return normalized
    valid = {choice[0] for choice in StaffUser.ROLE_CHOICES}
    if normalized in valid:
        return normalized
    raise serializers.ValidationError("Unknown role. Add the role in Roles first.")


class StaffUserCreateSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=255)
    username = serializers.CharField(max_length=150)
    email = serializers.EmailField(required=False, allow_blank=True, allow_null=True)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True)
    password = serializers.CharField(write_only=True, min_length=8, trim_whitespace=False)
    role = serializers.CharField(max_length=50)
    access_scope = serializers.ChoiceField(choices=StaffUser.ACCESS_SCOPE_CHOICES, required=False, default="all")

    def validate_role(self, value):
        return _validate_staff_role_slug(value)

    def validate_username(self, value):
        normalized = value.strip().lower()
        if StaffUser.objects.filter(username=normalized).exists():
            raise serializers.ValidationError("A staff user with this username already exists.")
        return normalized

    def validate_email(self, value):
        if not value:
            return None
        normalized = value.strip().lower()
        if StaffUser.objects.filter(email=normalized).exists():
            raise serializers.ValidationError("A staff user with this email already exists.")
        return normalized

    def validate_password(self, value):
        validate_password(value)
        return value


class StaffUserUpdateSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=255, required=False)
    username = serializers.CharField(max_length=150, required=False)
    email = serializers.EmailField(required=False, allow_blank=True, allow_null=True)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True)
    role = serializers.CharField(max_length=50, required=False)
    access_scope = serializers.ChoiceField(choices=StaffUser.ACCESS_SCOPE_CHOICES, required=False)
    is_active = serializers.BooleanField(required=False)

    def validate(self, attrs):
        allowed = {"full_name", "username", "email", "phone", "role", "access_scope", "is_active"}
        if not any(field in attrs for field in allowed):
            raise serializers.ValidationError(
                "At least one field is required: full_name, username, email, phone, role, access_scope, or is_active."
            )
        return attrs

    def validate_role(self, value):
        return _validate_staff_role_slug(value)

    def validate_username(self, value):
        normalized = (value or "").strip().lower()
        if not normalized:
            raise serializers.ValidationError("Username cannot be empty.")
        return normalized

    def validate_email(self, value):
        if not value:
            return None
        return value.strip().lower()


class AdminAlertSerializer(serializers.ModelSerializer):
    resolved_by_name = serializers.SerializerMethodField()
    formatted_message = serializers.SerializerMethodField()
    alert_type_label = serializers.SerializerMethodField()

    class Meta:
        model = AdminAlert
        fields = [
            "id",
            "key",
            "alert_type",
            "severity",
            "status",
            "title",
            "message",
            "formatted_message",
            "alert_type_label",
            "source_reference",
            "metadata",
            "occurrences",
            "first_seen_at",
            "last_seen_at",
            "acknowledged_at",
            "resolved_at",
            "resolved_by_name",
            "created_at",
            "updated_at",
        ]

    def get_resolved_by_name(self, obj):
        if not obj.resolved_by:
            return ""
        return obj.resolved_by.full_name

    def get_formatted_message(self, obj):
        request = self.context.get("request")
        viewer = getattr(request, "user", None) if request else None
        metadata = getattr(obj, "metadata", {})
        if not isinstance(metadata, dict):
            metadata = {}
        actor = (
            str(metadata.get("staff_name") or metadata.get("assigned_staff_name") or metadata.get("actor_staff_name") or "").strip()
        )
        if not actor and metadata.get("staff_id"):
            try:
                from core.models import StaffUser

                staff = StaffUser.objects.filter(id=int(metadata["staff_id"])).only("full_name", "username").first()
                if staff:
                    actor = (staff.full_name or staff.username or "").strip()
            except (TypeError, ValueError):
                actor = ""
        return format_alert_message(
            {
                "action_type": getattr(obj, "alert_type", ""),
                "metadata": metadata,
                "actor": actor or "System",
                "reference": getattr(obj, "source_reference", ""),
                "title": getattr(obj, "title", ""),
                "message": getattr(obj, "message", ""),
            },
            viewer_staff_id=getattr(viewer, "id", None),
            viewer_role=(getattr(viewer, "role", "") or "") if viewer else "",
        )

    def get_alert_type_label(self, obj):
        return get_alert_type_label(getattr(obj, "alert_type", ""))


class AdminAlertStatusUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=["acknowledged", "resolved", "dismissed"])


class EasyFlyPaymentLedgerSerializer(serializers.ModelSerializer):
    proof_uploaded = serializers.SerializerMethodField()
    proof_url = serializers.SerializerMethodField()
    proof_file_name = serializers.SerializerMethodField()

    class Meta:
        model = EasyFlyPaymentLedger
        fields = [
            "id",
            "booking",
            "date",
            "amount",
            "method",
            "proof_file",
            "proof_uploaded",
            "proof_url",
            "proof_file_name",
            "entered_by",
            "entered_by_staff_id",
            "status",
            "verified_by",
            "verified_by_staff_id",
            "verified_at",
            "notes",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "proof_uploaded",
            "proof_url",
            "proof_file_name",
            "verified_by",
            "verified_by_staff_id",
            "verified_at",
            "created_at",
            "updated_at",
        ]

    def get_proof_uploaded(self, obj):
        return bool(obj.proof_file)

    def get_proof_url(self, obj):
        if not obj.proof_file:
            return ""
        request = self.context.get("request")
        if request:
            return request.build_absolute_uri(obj.proof_file.url)
        return obj.proof_file.url

    def get_proof_file_name(self, obj):
        name_tokens = getattr(obj, "attachment_name_tokens", {}) or {}
        token = name_tokens.get("proof_file", "")
        if token:
            try:
                return decrypt_text_aes256(token)
            except Exception:
                pass
        if obj.proof_file:
            return Path(getattr(obj.proof_file, "name", "") or "").name
        return ""


class EasyFlyStaffRevenueEntrySerializer(serializers.ModelSerializer):
    receipt_uploaded = serializers.SerializerMethodField()
    receipt_url = serializers.SerializerMethodField()
    receipt_file_name = serializers.SerializerMethodField()

    class Meta:
        model = EasyFlyStaffRevenueEntry
        fields = [
            "id",
            "booking_reference",
            "customer_name",
            "supplier",
            "amount_paid",
            "amount_received",
            "pay_agreed",
            "govt_fees",
            "payment_mode",
            "receipt_file",
            "receipt_uploaded",
            "receipt_url",
            "receipt_file_name",
            "notes",
            "entry_date",
            "status",
            "entered_by",
            "entered_by_staff_id",
            "reviewed_by",
            "reviewed_by_staff_id",
            "reviewed_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "receipt_uploaded",
            "receipt_url",
            "receipt_file_name",
            "entry_date",
            "status",
            "entered_by",
            "entered_by_staff_id",
            "reviewed_by",
            "reviewed_by_staff_id",
            "reviewed_at",
            "created_at",
            "updated_at",
        ]

    def get_receipt_uploaded(self, obj):
        return bool(obj.receipt_file)

    def get_receipt_url(self, obj):
        if not obj.receipt_file:
            return ""
        request = self.context.get("request")
        if request:
            return request.build_absolute_uri(obj.receipt_file.url)
        return obj.receipt_file.url

    def get_receipt_file_name(self, obj):
        name_tokens = getattr(obj, "attachment_name_tokens", {}) or {}
        token = name_tokens.get("receipt_file", "")
        if token:
            try:
                return decrypt_text_aes256(token)
            except Exception:
                pass
        if obj.receipt_file:
            return Path(getattr(obj.receipt_file, "name", "") or "").name
        return ""


class EasyFlyPassengerSerializer(serializers.ModelSerializer):
    passport_uploaded = serializers.SerializerMethodField()
    passport_url = serializers.SerializerMethodField()
    passport_file_name = serializers.SerializerMethodField()

    class Meta:
        model = EasyFlyPassenger
        fields = [
            "id",
            "passenger_type",
            "first_name",
            "last_name",
            "dob",
            "passport_expiry",
            "passport_file",
            "passport_uploaded",
            "passport_url",
            "passport_file_name",
        ]
        read_only_fields = ["id", "passport_uploaded", "passport_url", "passport_file_name"]
        extra_kwargs = {
            "passport_file": {"required": False, "allow_null": True},
            "dob": {"required": False, "allow_null": True},
            "passport_expiry": {"required": False, "allow_null": True},
        }

    def _absolute_file_url(self, filename: str) -> str:
        if not filename:
            return ""
        request = self.context.get("request")
        if request is None:
            return filename
        return request.build_absolute_uri(filename)

    def get_passport_uploaded(self, obj) -> bool:
        return bool(obj.passport_file)

    def get_passport_url(self, obj) -> str:
        if not obj.passport_file:
            return ""
        return self._absolute_file_url(getattr(obj.passport_file, "url", "") or "")

    def get_passport_file_name(self, obj) -> str:
        if not obj.passport_file:
            return ""
        return Path(getattr(obj.passport_file, "name", "") or "").name


class EasyFlyBookingSerializer(serializers.ModelSerializer):
    docs = serializers.SerializerMethodField()
    attachments = serializers.SerializerMethodField()
    earnings = serializers.SerializerMethodField()
    payment_ledger = EasyFlyPaymentLedgerSerializer(many=True, read_only=True)
    passengers = EasyFlyPassengerSerializer(many=True, read_only=True)

    class Meta:
        model = EasyFlyBooking
        fields = [
            "id",
            "sr_no",
            "supplier",
            "invoice_number",
            "pnr",
            "pax_name",
            "airline_code",
            "from_airport",
            "to_airport",
            "dep_date",
            "return_date",
            "amount_paid",
            "amount_received",
            "pay_agreed",
            "amount_due",
            "extra_amount",
            "payment_due_date",
            "refund_status",
            "schedule_change",
            "payment_mode",
            "docs",
            "attachments",
            "invoice_file",
            "atol_file",
            "passport_file",
            "age_screenshot_file",
            "payment_screenshot_file",
            "receipt_file",
            "transfer_screenshot_file",
            "ticket_file",
            "created_by_staff_id",
            "is_youth_category",
            "deposit_type",
            "receipt_received",
            "refund_received_from_supplier",
            "given_to_customer",
            "is_reissued",
            "razorpay_order_id",
            "razorpay_payment_id",
            "razorpay_signature",
            "payment_status",
            "payment_ledger",
            "passengers",
            "earnings",
            "created_at",
            "updated_at",
        ]

    def validate(self, attrs):
        dep_date = attrs.get("dep_date")
        return_date = attrs.get("return_date", getattr(self.instance, "return_date", None))
        today = timezone.localdate()

        if dep_date and self.instance is None and dep_date < today:
            raise serializers.ValidationError({"dep_date": "Departure date cannot be in the past."})

        dep_date_for_check = dep_date or getattr(self.instance, "dep_date", None)
        if dep_date_for_check and return_date and return_date < dep_date_for_check:
            raise serializers.ValidationError({"return_date": "Return date must be after departure date."})

        return attrs

    def _absolute_file_url(self, filename: str) -> str:
        if not filename:
            return ""

        request = self.context.get("request")
        if request is None:
            return filename

        return request.build_absolute_uri(filename)

    def get_docs(self, obj):
        return {
            "invoice": bool(obj.docs_invoice or obj.invoice_file),
            "atol": bool(obj.docs_atol or obj.atol_file),
            "passport": bool(obj.docs_passport or obj.passport_file),
        }

    def get_attachments(self, obj):
        name_tokens = getattr(obj, "attachment_name_tokens", {}) or {}

        def resolve_name(field_value, token_key: str) -> str:
            token = name_tokens.get(token_key, "")
            if token:
                try:
                    return decrypt_text_aes256(token)
                except Exception:
                    pass
            if field_value:
                return Path(getattr(field_value, "name", "") or "").name or Path(str(field_value)).name
            return ""

        return {
            "invoice": {"uploaded": bool(obj.invoice_file), "url": self._absolute_file_url(getattr(obj.invoice_file, "url", "")) if obj.invoice_file else "", "name": resolve_name(obj.invoice_file, "invoice_file")},
            "atol": {"uploaded": bool(obj.atol_file), "url": self._absolute_file_url(getattr(obj.atol_file, "url", "")) if obj.atol_file else "", "name": resolve_name(obj.atol_file, "atol_file")},
            "passport": {"uploaded": bool(obj.passport_file), "url": self._absolute_file_url(getattr(obj.passport_file, "url", "")) if obj.passport_file else "", "name": resolve_name(obj.passport_file, "passport_file")},
            "age_screenshot": {"uploaded": bool(obj.age_screenshot_file), "url": self._absolute_file_url(getattr(obj.age_screenshot_file, "url", "")) if obj.age_screenshot_file else "", "name": resolve_name(obj.age_screenshot_file, "age_screenshot_file")},
            "payment_screenshot": {"uploaded": bool(obj.payment_screenshot_file), "url": self._absolute_file_url(getattr(obj.payment_screenshot_file, "url", "")) if obj.payment_screenshot_file else "", "name": resolve_name(obj.payment_screenshot_file, "payment_screenshot_file")},
            "receipt": {"uploaded": bool(obj.receipt_file), "url": self._absolute_file_url(getattr(obj.receipt_file, "url", "")) if obj.receipt_file else "", "name": resolve_name(obj.receipt_file, "receipt_file")},
            "transfer_screenshot": {"uploaded": bool(obj.transfer_screenshot_file), "url": self._absolute_file_url(getattr(obj.transfer_screenshot_file, "url", "")) if obj.transfer_screenshot_file else "", "name": resolve_name(obj.transfer_screenshot_file, "transfer_screenshot_file")},
            "ticket": {
                "uploaded": bool(obj.ticket_file),
                "url": self._absolute_file_url(getattr(obj.ticket_file, "url", "")) if obj.ticket_file else "",
                "name": resolve_name(obj.ticket_file, "ticket_file"),
            },
        }

    def create(self, validated_data):
        pay_agreed = int(validated_data.get("pay_agreed", 0) or 0)
        amount_received = int(validated_data.get("amount_received", 0) or 0)
        validated_data["amount_due"] = max(0, pay_agreed - amount_received)
        return super().create(validated_data)

    def update(self, instance, validated_data):
        updated = super().update(instance, validated_data)
        pay_agreed = int(updated.pay_agreed or 0)
        amount_received = int(updated.amount_received or 0)
        updated.amount_due = max(0, pay_agreed - amount_received)
        updated.save(update_fields=["amount_due", "updated_at"])
        return updated

    def get_earnings(self, obj):
        return int(obj.amount_received or 0) - int(obj.amount_paid or 0)


class FeePlanSerializer(serializers.ModelSerializer):
    class Meta:
        model = FeePlan
        fields = [
            "id",
            "plan_code",
            "label",
            "fee",
            "is_default",
            "is_active",
            "display_order",
        ]


class ServiceSerializer(serializers.ModelSerializer):
    category = serializers.SerializerMethodField()
    category_id = serializers.IntegerField(source="category.id", read_only=True, allow_null=True)
    category_name = serializers.SerializerMethodField()
    category_display_order = serializers.SerializerMethodField()
    plans = serializers.SerializerMethodField()
    combo_components = serializers.SerializerMethodField()

    class Meta:
        model = Service
        fields = [
            "id",
            "service_name",
            "description",
            "base_fee",
            "government_fee",
            "total_fee",
            "audit_fee",
            "service_type",
            "category",
            "category_id",
            "category_name",
            "category_display_order",
            "plans",
            "combo_components",
            "processing_time_days",
            "is_active",
            "show_on_homepage",
            "created_at",
            "updated_at",
        ]

    def get_category(self, obj):
        if obj.category_id and getattr(obj, "category", None):
            return obj.category.slug
        if getattr(obj, "service_type", "") == "combo":
            return "combo"
        return "other"

    def get_category_name(self, obj):
        if obj.category_id and getattr(obj, "category", None):
            return obj.category.name
        if getattr(obj, "service_type", "") == "combo":
            return "Combo"
        return "Others"

    def get_combo_components(self, obj):
        """Return full combo component data (not just IDs) for frontend routing"""
        return [
            {
                "id": comp.id,
                "name": comp.service_name,
                "serviceType": comp.service_type,
                "totalFee": comp.total_fee,
            }
            for comp in obj.combo_components.all()
        ]

    def get_category_display_order(self, obj):
        if obj.category_id and getattr(obj, "category", None):
            return int(obj.category.display_order or 0)
        if getattr(obj, "service_type", "") == "combo":
            return 60
        return 50

    def get_plans(self, obj):
        plans = obj.fee_plans.filter(is_active=True).order_by("display_order", "id")
        return FeePlanSerializer(plans, many=True).data


class ApplicationSerializer(serializers.ModelSerializer):
    service_name = serializers.SerializerMethodField()
    service_type = serializers.SerializerMethodField()
    kanban_stage = serializers.CharField(read_only=True)
    customer_name = serializers.SerializerMethodField()
    assigned_staff = serializers.SerializerMethodField()
    assigned_staff_id = serializers.SerializerMethodField()
    document_count = serializers.SerializerMethodField()
    latest_audit_id = serializers.SerializerMethodField()
    is_express = serializers.SerializerMethodField()
    pending_misc_charge_count = serializers.SerializerMethodField()
    combo_group_reference = serializers.SerializerMethodField()
    questionnaire_answers = serializers.SerializerMethodField()

    def get_combo_group_reference(self, obj):
        combo_group = getattr(obj, "combo_group", None)
        return combo_group.reference_number if combo_group else None

    def get_questionnaire_answers(self, obj):
        loader = getattr(obj, "load_questionnaire_answers", None)
        if callable(loader):
            return loader()
        return {}

    def get_service_name(self, obj):
        service = getattr(obj, "service", None)
        if service is not None:
            return service.service_name
        return getattr(obj, "service_type", "") or ""

    def get_service_type(self, obj):
        service = getattr(obj, "service", None)
        if service is not None:
            return service.service_type
        return getattr(obj, "service_type", "") or ""

    def get_is_express(self, obj):
        from core.evisa import plan_code_is_express

        return plan_code_is_express(getattr(obj, "fee_plan_code", "") or "")

    def get_latest_audit_id(self, obj):
        latest = obj.audit_reports.order_by("-created_at").only("id").first()
        return latest.id if latest else None

    def get_customer_name(self, obj):
        return resolve_application_customer_name(obj)

    def _current_stage_open_task(self, obj):
        from core.staff_case_access import (
            get_newest_open_task,
            get_open_task_for_kanban_stage,
            resolve_application_kanban_stage,
        )

        missing = object()
        cached = getattr(obj, "_current_stage_open_task_cache", missing)
        if cached is not missing:
            return cached
        kanban = resolve_application_kanban_stage(obj).strip().upper()
        task = get_open_task_for_kanban_stage(obj.pk, kanban)
        if task is None:
            task = get_newest_open_task(obj.pk)
        obj._current_stage_open_task_cache = task
        return task

    def get_assigned_staff_id(self, obj):
        task = self._current_stage_open_task(obj)
        if task is not None:
            return task.assigned_staff_id
        return None

    def get_assigned_staff(self, obj):
        """
        Prefer the current open stage task assignee.
        If that step is unassigned, show Unassigned (do not fall back to the previous owner).
        """
        task = self._current_stage_open_task(obj)
        if task is not None:
            staff = getattr(task, "assigned_staff", None)
            if staff and getattr(staff, "is_active", True):
                label = (getattr(staff, "full_name", None) or getattr(staff, "username", None) or "").strip()
                return label or None
            return None

        staff = None
        prefetched = getattr(obj, "_prefetched_objects_cache", None)
        if isinstance(prefetched, dict) and "tasks" in prefetched:
            for item in obj.tasks.all():
                if item.assigned_staff_id:
                    staff = item.assigned_staff
                    break
        else:
            any_task = (
                Task.objects.filter(application_id=obj.pk, assigned_staff__isnull=False)
                .select_related("assigned_staff")
                .order_by("-updated_at", "-id")
                .first()
            )
            if any_task:
                staff = any_task.assigned_staff

        if staff and getattr(staff, "is_active", True):
            label = (getattr(staff, "full_name", None) or getattr(staff, "username", None) or "").strip()
            if label:
                return label

        logs = getattr(obj, "audit_logs", []) or []
        for entry in reversed(logs):
            if not isinstance(entry, dict):
                continue
            actor = str(entry.get("actor") or "")
            if actor.startswith("staff:"):
                return actor.replace("staff:", "", 1).strip() or None
        return None

    def get_document_count(self, obj):
        return obj.documents.count()

    def get_pending_misc_charge_count(self, obj):
        annotated = getattr(obj, "pending_misc_charge_count", None)
        if annotated is not None and not callable(annotated):
            try:
                return int(annotated)
            except (TypeError, ValueError):
                pass
        return obj.misc_charges.filter(status="sent").count()

    class Meta:
        model = Application
        fields = [
            "id",
            "reference_number",
            "file_number",
            "case_type",
            "service",
            "service_name",
            "service_type",
            "current_stage",
            "kanban_stage",
            "customer_name",
            "assigned_staff",
            "assigned_staff_id",
            "document_count",
            "latest_audit_id",
            "pending_misc_charge_count",
            "combo_group_reference",
            "questionnaire_answers",
            "application_status",
            "application_date",
            "submission_date",
            "approval_date",
            "completion_date",
            "notes",
            "created_by",
            "audit_fee_pence",
            "audit_fee_paid",
            "audit_fee_paid_at",
            "audit_payment_order_id",
            "audit_payment_id",
            "audit_payment_status",
            "audit_skipped",
            "audit_skip_disclaimer_accepted",
            "audit_skipped_at",
            "audit_result",
            "auditor_notes",
            "flagged_documents",
            "correction_requested_at",
            "correction_resubmitted_at",
            "audit_logs",
            "service_total_pence",
            "audit_credit_pence",
            "amount_due_pence",
            "fee_plan_code",
            "fee_plan_fee_pence",
            "pricing_country_slug",
            "is_express",
            "quoted_fee",
            "quote_amount_pence",
            "quote_notes",
            "quote_status",
            "quote_set_at",
            "quote_expires_at",
            "full_payment_order_id",
            "full_payment_id",
            "full_payment_status",
            "full_payment_paid_at",
            "payment_confirmed",
            "payment_confirmed_at",
            "email_confirmed",
            "email_confirmed_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "reference_number",
            "file_number",
            "case_type",
            "application_date",
            "created_by",
            "audit_fee_pence",
            "audit_fee_paid",
            "audit_fee_paid_at",
            "audit_payment_order_id",
            "audit_payment_id",
            "audit_payment_status",
            "audit_skipped",
            "audit_skip_disclaimer_accepted",
            "audit_skipped_at",
            "audit_result",
            "auditor_notes",
            "flagged_documents",
            "correction_requested_at",
            "correction_resubmitted_at",
            "audit_logs",
            "service_total_pence",
            "audit_credit_pence",
            "amount_due_pence",
            "fee_plan_code",
            "fee_plan_fee_pence",
            "is_express",
            "quoted_fee",
            "quote_amount_pence",
            "quote_notes",
            "quote_status",
            "quote_set_at",
            "quote_expires_at",
            "full_payment_order_id",
            "full_payment_id",
            "full_payment_status",
            "full_payment_paid_at",
            "payment_confirmed",
            "payment_confirmed_at",
            "email_confirmed",
            "email_confirmed_at",
            "created_at",
            "updated_at",
        ]


class DocumentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Document
        fields = "__all__"
        read_only_fields = [
            "id",
            "application",
            "original_filename",
            "stored_filename",
            "is_encrypted",
            "encryption_algorithm",
            "upload_date",
            "created_at",
            "updated_at",
        ]


class ApostillePreCheckSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=255)
    email = serializers.EmailField()
    phone_number = serializers.CharField(max_length=20, required=False, allow_blank=True)
    country = serializers.CharField(max_length=100, required=False, allow_blank=True)
    document_type = serializers.CharField(max_length=120, required=False, allow_blank=True)
    document_issued_in = serializers.CharField(max_length=120, required=False, allow_blank=True)
    purpose = serializers.CharField(max_length=255, required=False, allow_blank=True)
    notes = serializers.CharField(required=False, allow_blank=True)


class ApostilleTrackLookupSerializer(serializers.Serializer):
    email = serializers.EmailField()


class AuditReportSerializer(serializers.ModelSerializer):
    class Meta:
        model = AuditReport
        fields = "__all__"
        read_only_fields = ["id", "application", "created_at", "updated_at"]


class AuditFindingSerializer(serializers.ModelSerializer):
    class Meta:
        model = AuditFinding
        fields = "__all__"


class DocumentChecklistItemSerializer(serializers.Serializer):
    id = serializers.CharField()
    document_type = serializers.CharField()
    document_name = serializers.CharField()
    description = serializers.CharField()
    common_mistakes = serializers.CharField(allow_blank=True, required=False)
    required = serializers.BooleanField()
    status = serializers.CharField()
    uploaded_file_name = serializers.CharField(allow_blank=True, required=False)
    file_path = serializers.CharField(allow_blank=True, required=False)
    finding_type = serializers.CharField(allow_blank=True, required=False)
    priority = serializers.CharField(allow_blank=True, required=False)
    verification_status = serializers.CharField(allow_blank=True, required=False)


class DocumentAuditSerializer(serializers.ModelSerializer):
    reference_number = serializers.CharField(source="application.reference_number", read_only=True)
    file_number = serializers.CharField(source="application.file_number", read_only=True)
    service_name = serializers.CharField(source="application.service.service_name", read_only=True)
    audit_result = serializers.SerializerMethodField()
    auditor_notes = serializers.SerializerMethodField()
    flagged_documents = serializers.SerializerMethodField()
    checklist_items = serializers.SerializerMethodField()
    findings = serializers.SerializerMethodField()
    audit_fee_pence = serializers.IntegerField(source="application.audit_fee_pence", read_only=True)
    audit_fee_paid = serializers.BooleanField(source="application.audit_fee_paid", read_only=True)
    audit_payment_status = serializers.CharField(source="application.audit_payment_status", read_only=True)
    service_total_pence = serializers.IntegerField(source="application.service_total_pence", read_only=True)
    audit_credit_pence = serializers.IntegerField(source="application.audit_credit_pence", read_only=True)
    amount_due_pence = serializers.IntegerField(source="application.amount_due_pence", read_only=True)
    full_payment_status = serializers.CharField(source="application.full_payment_status", read_only=True)

    class Meta:
        model = AuditReport
        fields = [
            "id",
            "reference_number",
            "file_number",
            "service_name",
            "audit_status",
            "overall_status",
            "audit_date",
            "auditor_notes",
            "audit_report_file",
            "audit_result",
            "flagged_documents",
            "checklist_items",
            "findings",
            "audit_fee_pence",
            "audit_fee_paid",
            "audit_payment_status",
            "service_total_pence",
            "audit_credit_pence",
            "amount_due_pence",
            "full_payment_status",
            "created_at",
            "updated_at",
        ]

    def get_audit_result(self, obj):
        result = getattr(obj.application, "audit_result", "pending")
        if result != "pending":
            return result
        return {
            "pass": "green",
            "needs_correction": "amber",
            "incomplete": "pending",
        }.get(obj.overall_status, "pending")

    def get_auditor_notes(self, obj):
        if obj.auditor_notes:
            return obj.auditor_notes
        return getattr(obj.application, "auditor_notes", "")

    def get_flagged_documents(self, obj):
        flagged_documents = getattr(obj.application, "flagged_documents", []) or []
        if flagged_documents:
            return flagged_documents

        return [
            finding.document.document_name or finding.document.document_type
            for finding in obj.findings.select_related("document").all()
            if finding.document
        ]

    def get_checklist_items(self, obj):
        document_rows = []
        for document in obj.application.documents.all().order_by("-created_at"):
            finding = obj.findings.filter(document=document).order_by("-created_at").first()
            document_rows.append(
                {
                    "id": document.id,
                    "document_type": document.document_type,
                    "document_name": document.document_name or document.get_document_type_display(),
                    "description": document.document_name or document.get_document_type_display(),
                    "common_mistakes": finding.required_action if finding else "",
                    "required": True,
                    "status": document.verification_status or "pending",
                    "uploaded_file_name": document.original_filename or document.stored_filename or "",
                    "file_path": document.file_path or "",
                    "finding_type": finding.finding_type if finding else "",
                    "priority": finding.priority if finding else "",
                    "verification_status": document.verification_status or "pending",
                }
            )

        return DocumentChecklistItemSerializer(document_rows, many=True).data

    def get_findings(self, obj):
        return AuditFindingSerializer(obj.findings.all().order_by("-created_at"), many=True).data


class AuditPaymentCreateOrderSerializer(serializers.Serializer):
    reference_number = serializers.CharField(max_length=100)
    notes = serializers.CharField(required=False, allow_blank=True)


class AuditPaymentVerifySerializer(serializers.Serializer):
    reference_number = serializers.CharField(max_length=100)
    stripe_session_id = serializers.CharField(max_length=255)


class AuditSkipSerializer(serializers.Serializer):
    reference_number = serializers.CharField(max_length=100)
    disclaimer_accepted = serializers.BooleanField()
    notes = serializers.CharField(required=False, allow_blank=True)

    def validate_disclaimer_accepted(self, value):
        if not value:
            raise serializers.ValidationError("Risk disclaimer must be accepted to skip audit.")
        return value


class TaskSerializer(serializers.ModelSerializer):
    assigned_staff_name = serializers.CharField(source='assigned_staff.full_name', read_only=True)
    assigned_staff_id = serializers.IntegerField(source='assigned_staff.id', read_only=True)
    application_reference = serializers.CharField(source='application.reference_number', read_only=True)
    application_date = serializers.DateTimeField(source='application.application_date', read_only=True)
    customer_name = serializers.SerializerMethodField()
    task_label = serializers.SerializerMethodField()
    is_express = serializers.SerializerMethodField()
    fee_plan_code = serializers.CharField(source="application.fee_plan_code", read_only=True)

    class Meta:
        model = Task
        fields = [
            'id',
            'application',
            'application_reference',
            'application_date',
            'customer_name',
            'fee_plan_code',
            'is_express',
            'assigned_to',
            'assigned_staff',
            'assigned_staff_id',
            'assigned_staff_name',
            'created_by',
            'task_type',
            'task_label',
            'description',
            'status',
            'priority',
            'deadline',
            'sla_hours',
            'time_taken_minutes',
            'completed_at',
            'is_sla_breached',
            'completion_notes',
            'created_at',
            'updated_at',
        ]
        read_only_fields = [
            'id',
            'assigned_to',
            'created_by',
            'created_at',
            'updated_at',
        ]

    def get_customer_name(self, obj):
        return resolve_application_customer_name(getattr(obj, "application", None))

    def get_task_label(self, obj):
        return resolve_task_type_label(obj)

    def get_is_express(self, obj):
        from core.services.task_routing_service import application_is_express

        return application_is_express(getattr(obj, "application", None))

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["description"] = format_task_description_for_display(data.get("description"))
        return data


class TaskListSerializer(serializers.ModelSerializer):
    assigned_staff_name = serializers.CharField(source='assigned_staff.full_name', read_only=True)
    assigned_staff_role = serializers.CharField(source='assigned_staff.role', read_only=True)
    completed_by_name = serializers.CharField(source='completed_by.full_name', read_only=True)
    application_reference = serializers.CharField(source='application.reference_number', read_only=True)
    application_date = serializers.DateTimeField(source='application.application_date', read_only=True)
    service_name = serializers.SerializerMethodField()
    customer_name = serializers.SerializerMethodField()
    task_label = serializers.SerializerMethodField()
    effective_status = serializers.SerializerMethodField()
    application_stage = serializers.CharField(source='application.current_stage', read_only=True)
    application_status = serializers.CharField(source='application.application_status', read_only=True)
    application_kanban_stage = serializers.CharField(source='application.kanban_stage', read_only=True)
    application_step_complete = serializers.SerializerMethodField()
    is_express = serializers.SerializerMethodField()
    fee_plan_code = serializers.CharField(source="application.fee_plan_code", read_only=True)

    class Meta:
        model = Task
        fields = [
            'id',
            'application',
            'application_reference',
            'application_date',
            'service_name',
            'assigned_staff',
            'assigned_staff_name',
            'assigned_staff_role',
            'customer_name',
            'task_type',
            'task_label',
            'description',
            'status',
            'effective_status',
            'application_stage',
            'application_status',
            'application_kanban_stage',
            'application_step_complete',
            'fee_plan_code',
            'is_express',
            'priority',
            'deadline',
            'completion_notes',
            'created_at',
            'updated_at',
            'completed_at',
            'completed_by',
            'completed_by_name',
        ]

    def get_service_name(self, obj):
        application = getattr(obj, "application", None)
        service = getattr(application, "service", None) if application else None
        if service is not None:
            return getattr(service, "service_name", "") or ""
        return getattr(application, "service_type", "") or "" if application else ""

    def get_effective_status(self, obj):
        from core.services.task_completion_service import resolve_task_effective_status

        return resolve_task_effective_status(obj, getattr(obj, "application", None))

    def get_customer_name(self, obj):
        return resolve_application_customer_name(getattr(obj, "application", None))

    def get_task_label(self, obj):
        return resolve_task_type_label(obj)

    def get_application_step_complete(self, obj):
        from core.staff_case_access import is_staff_kanban_step_resting

        application = getattr(obj, "application", None)
        if application is None:
            return False
        return is_staff_kanban_step_resting(application)

    def get_is_express(self, obj):
        from core.services.task_routing_service import application_is_express

        return application_is_express(getattr(obj, "application", None))

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["description"] = format_task_description_for_display(data.get("description"))
        if not getattr(instance, "assigned_staff_id", None):
            data["assigned_staff"] = None
            data["assigned_staff_name"] = None
            data["assigned_staff_role"] = None
        if not getattr(instance, "completed_by_id", None):
            data["completed_by"] = None
            data["completed_by_name"] = None
        return data


class FullPaymentCreateOrderSerializer(serializers.Serializer):
    reference_number = serializers.CharField(max_length=100)
    fee_plan_code = serializers.CharField(max_length=64, required=False, allow_blank=True)


class FullPaymentSerializer(serializers.Serializer):
    reference_number = serializers.CharField(max_length=100)
    stripe_session_id = serializers.CharField(max_length=255)


class CartFullPaymentCreateOrderSerializer(serializers.Serializer):
    reference_numbers = serializers.ListField(
        child=serializers.CharField(max_length=100),
        min_length=1,
        max_length=20,
    )


class CartFullPaymentSerializer(serializers.Serializer):
    reference_numbers = serializers.ListField(
        child=serializers.CharField(max_length=100),
        min_length=1,
        max_length=20,
    )
    stripe_session_id = serializers.CharField(max_length=255)


class PassportRenewalRequestSerializer(serializers.Serializer):
    reference_number = serializers.CharField(max_length=100)


class PassportRenewalQuoteDetailSerializer(serializers.Serializer):
    reference_number = serializers.CharField(max_length=100)


class PassportCaseQuoteDetailSerializer(serializers.Serializer):
    file_number = serializers.CharField(max_length=100)


class PassportRenewalQuotePaymentSerializer(serializers.Serializer):
    reference_number = serializers.CharField(max_length=100)
    stripe_session_id = serializers.CharField(max_length=255, required=False)


class AdminPassportRenewalSetQuoteSerializer(serializers.Serializer):
    quote_amount_pence = serializers.IntegerField(min_value=1)
    quote_notes = serializers.CharField(required=False, allow_blank=True)
    valid_days = serializers.IntegerField(required=False, min_value=1, default=7)


class OrderSerializer(serializers.ModelSerializer):
    class Meta:
        model = Order
        fields = "__all__"
        read_only_fields = ["id", "application", "created_at", "updated_at"]


class SupportTicketSerializer(serializers.ModelSerializer):
    class Meta:
        model = SupportTicket
        fields = "__all__"
        read_only_fields = ["id", "user", "created_at", "updated_at"]


class TestimonialSerializer(serializers.ModelSerializer):
    application_reference = serializers.SerializerMethodField()

    class Meta:
        model = Testimonial
        fields = [
            "id",
            "application_reference",
            "author_name",
            "testimonial_text",
            "service_type",
            "rating",
            "created_at",
        ]

    def get_application_reference(self, obj):
        if obj.application_id and obj.application:
            return obj.application.reference_number
        return ""


class TestimonialCreateSerializer(serializers.ModelSerializer):
    application_reference = serializers.CharField(required=False, allow_blank=True, write_only=True)

    class Meta:
        model = Testimonial
        fields = [
            "author_name",
            "testimonial_text",
            "service_type",
            "rating",
            "application_reference",
        ]

    def validate_rating(self, value):
        if value < 1 or value > 5:
            raise serializers.ValidationError("Rating must be between 1 and 5.")
        return value


class AuthUserMeSerializer(serializers.ModelSerializer):
    class Meta:
        model = AuthUser
        fields = [
            "id",
            "username",
            "email",
            "first_name",
            "last_name",
            "is_active",
            "date_joined",
            "is_staff",
            "is_superuser",
        ]


# ============================================
# COOKIE CONSENT SERIALIZERS
# ============================================

class CookieConsentSerializer(serializers.ModelSerializer):
    """Serializer for tracking and managing user cookie preferences"""
    is_expired = serializers.SerializerMethodField()

    class Meta:
        model = CookieConsent
        fields = [
            'id',
            'user',
            'status',
            'essential_accepted',
            'analytics_accepted',
            'marketing_accepted',
            'preferences_accepted',
            'consent_date',
            'last_updated_date',
            'expires_at',
            'is_expired',
            'page_url',
            'referred_from',
        ]
        read_only_fields = ['id', 'user', 'consent_date', 'last_updated_date', 'is_expired']

    def get_is_expired(self, obj):
        return obj.is_expired


class CookieConsentCreateSerializer(serializers.Serializer):
    """Simplified serializer for creating/updating cookie consent"""
    status = serializers.ChoiceField(choices=['accepted', 'declined', 'managed', 'withdrawn'])
    essential_accepted = serializers.BooleanField(default=True)
    analytics_accepted = serializers.BooleanField(default=False)
    marketing_accepted = serializers.BooleanField(default=False)
    preferences_accepted = serializers.BooleanField(default=False)
    page_url = serializers.URLField(required=False, allow_blank=True)
    referred_from = serializers.CharField(required=False, allow_blank=True, max_length=50)

    def validate(self, data):
        # Ensure at least essential cookies are accepted if status is 'accepted'
        if data['status'] == 'accepted' and not data['essential_accepted']:
            raise serializers.ValidationError(
                "Essential cookies must be accepted when status is 'accepted'"
            )
        return data
