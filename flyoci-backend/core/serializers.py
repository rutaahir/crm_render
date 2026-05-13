import secrets

from django.contrib.auth.models import User as AuthUser
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from core.utils.alert_formatters import format_alert_message, get_alert_type_label
from core.models import (
    AdminAlert,
    Application,
    AuditFinding,
    AuditReport,
    CookieConsent,
    Document,
    Order,
    Service,
    StaffUser,
    SupportTicket,
    Task,
    Testimonial,
    User,
)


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


class StaffUserCreateSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=255)
    username = serializers.CharField(max_length=150)
    email = serializers.EmailField(required=False, allow_blank=True, allow_null=True)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True)
    password = serializers.CharField(write_only=True, min_length=8, trim_whitespace=False)
    role = serializers.ChoiceField(choices=StaffUser.ROLE_CHOICES)
    access_scope = serializers.ChoiceField(choices=StaffUser.ACCESS_SCOPE_CHOICES, required=False, default="all")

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
    email = serializers.EmailField(required=False, allow_blank=True, allow_null=True)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True)
    role = serializers.ChoiceField(choices=StaffUser.ROLE_CHOICES, required=False)
    access_scope = serializers.ChoiceField(choices=StaffUser.ACCESS_SCOPE_CHOICES, required=False)
    is_active = serializers.BooleanField(required=False)

    def validate(self, attrs):
        allowed = {"full_name", "email", "phone", "role", "access_scope", "is_active"}
        if not any(field in attrs for field in allowed):
            raise serializers.ValidationError("At least one field is required: full_name, email, phone, role, access_scope, or is_active.")
        return attrs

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
        return format_alert_message(
            {
                "action_type": getattr(obj, "alert_type", ""),
                "metadata": getattr(obj, "message", "") or getattr(obj, "metadata", {}),
                "actor": "System Admin",
                "reference": getattr(obj, "source_reference", ""),
            }
        )

    def get_alert_type_label(self, obj):
        return get_alert_type_label(getattr(obj, "alert_type", ""))


class AdminAlertStatusUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=["acknowledged", "resolved", "dismissed"])


class ServiceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Service
        fields = "__all__"


class ApplicationSerializer(serializers.ModelSerializer):
    service_name = serializers.CharField(source="service.service_name", read_only=True)
    service_type = serializers.CharField(source="service.service_type", read_only=True)
    kanban_stage = serializers.CharField(read_only=True)
    customer_name = serializers.SerializerMethodField()
    assigned_staff = serializers.SerializerMethodField()
    document_count = serializers.SerializerMethodField()

    def get_customer_name(self, obj):
        first_name = (getattr(obj.user, "first_name", "") or "").strip()
        last_name = (getattr(obj.user, "last_name", "") or "").strip()
        full_name = f"{first_name} {last_name}".strip()
        return full_name or getattr(obj.user, "email", "") or f"Customer {obj.user_id}"

    def get_assigned_staff(self, obj):
        logs = getattr(obj, "audit_logs", []) or []
        for entry in reversed(logs):
            actor = entry.get("actor", "")
            if actor.startswith("staff:"):
                return actor.replace("staff:", "")
        return None

    def get_document_count(self, obj):
        return obj.documents.count()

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
            "document_count",
            "application_status",
            "application_date",
            "submission_date",
            "approval_date",
            "completion_date",
            "notes",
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
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "reference_number",
            "file_number",
            "case_type",
            "application_date",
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
    razorpay_order_id = serializers.CharField(max_length=255)
    razorpay_payment_id = serializers.CharField(max_length=255)
    razorpay_signature = serializers.CharField(max_length=255)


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

    class Meta:
        model = Task
        fields = [
            'id',
            'application',
            'application_reference',
            'assigned_to',
            'assigned_staff',
            'assigned_staff_id',
            'assigned_staff_name',
            'created_by',
            'task_type',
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


class TaskListSerializer(serializers.ModelSerializer):
    assigned_staff_name = serializers.CharField(source='assigned_staff.full_name', read_only=True)
    assigned_staff_role = serializers.CharField(source='assigned_staff.role', read_only=True)
    application_reference = serializers.CharField(source='application.reference_number', read_only=True)
    customer_name = serializers.SerializerMethodField()

    class Meta:
        model = Task
        fields = [
            'id',
            'application',
            'application_reference',
            'assigned_staff',
            'assigned_staff_name',
            'assigned_staff_role',
            'customer_name',
            'task_type',
            'status',
            'priority',
            'deadline',
            'created_at',
        ]

    def get_customer_name(self, obj):
        first_name = (getattr(obj.application.user, "first_name", "") or "").strip()
        last_name = (getattr(obj.application.user, "last_name", "") or "").strip()
        full_name = f"{first_name} {last_name}".strip()
        return full_name or getattr(obj.application.user, "email", "") or f"Customer {obj.application.user_id}"


class FullPaymentCreateOrderSerializer(serializers.Serializer):
    reference_number = serializers.CharField(max_length=100)


class FullPaymentSerializer(serializers.Serializer):
    reference_number = serializers.CharField(max_length=100)
    razorpay_order_id = serializers.CharField(max_length=255)
    razorpay_payment_id = serializers.CharField(max_length=255)
    razorpay_signature = serializers.CharField(max_length=255)


class PassportRenewalRequestSerializer(serializers.Serializer):
    reference_number = serializers.CharField(max_length=100)


class PassportRenewalQuoteDetailSerializer(serializers.Serializer):
    reference_number = serializers.CharField(max_length=100)


class PassportCaseQuoteDetailSerializer(serializers.Serializer):
    file_number = serializers.CharField(max_length=100)


class PassportRenewalQuotePaymentSerializer(serializers.Serializer):
    reference_number = serializers.CharField(max_length=100)
    razorpay_order_id = serializers.CharField(max_length=255, required=False)
    razorpay_payment_id = serializers.CharField(max_length=255, required=False)
    razorpay_signature = serializers.CharField(max_length=255, required=False)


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
