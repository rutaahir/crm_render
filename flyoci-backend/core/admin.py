from django import forms
from django.contrib import admin
from core.services.passport_quote_service import send_passport_quote_dashboard_email
from .models import (
    User, Service, Category, FeePlan, OriginCountry, OriginCountryVisaOption, HomepageModule, HomepageSettings,
    MailCredential,
    Country, City, CountryServiceOffering, CityServiceOffering,
    Application, MiscCharge, Document, DocumentDeletionRequest, DocumentRequirement, ServiceQuestion, ServiceReminder, ServiceReminderSendLog, AuditReport,
    AuditFinding, Order, Payment, SupportTicket, Testimonial, BlogCategory, BlogPost,
    Lead, Task, InternalChat, ActivityLog, Invoice,
    SLAPolicy, ComplianceRecord, TeamPerformance, WorkflowStage,
    Vendor, PartnerReferral, Contact
)


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = ('email', 'first_name', 'last_name', 'country', 'is_eligible', 'created_at')
    list_filter = ('country', 'is_eligible', 'created_at')
    search_fields = ('email', 'first_name', 'last_name')
    readonly_fields = ('created_at', 'updated_at')


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ('name', 'slug', 'display_order', 'is_active')
    list_filter = ('is_active',)
    search_fields = ('name', 'slug')
    prepopulated_fields = {'slug': ('name',)}
    ordering = ('display_order', 'name')


@admin.register(BlogCategory)
class BlogCategoryAdmin(admin.ModelAdmin):
    list_display = ('name', 'slug', 'display_order', 'is_active')
    list_filter = ('is_active',)
    search_fields = ('name', 'slug')
    prepopulated_fields = {'slug': ('name',)}
    ordering = ('display_order', 'name')


@admin.register(BlogPost)
class BlogPostAdmin(admin.ModelAdmin):
    list_display = ('title', 'category', 'author_name', 'is_published', 'show_on_homepage', 'published_at')
    list_filter = ('is_published', 'show_on_homepage', 'category')
    search_fields = ('title', 'slug', 'excerpt')
    prepopulated_fields = {'slug': ('title',)}
    readonly_fields = ('created_at', 'updated_at')


@admin.register(Service)
class ServiceAdmin(admin.ModelAdmin):
    list_display = ('service_name', 'service_type', 'category', 'base_fee', 'government_fee', 'total_fee', 'audit_fee', 'show_on_homepage', 'is_active')
    list_filter = ('service_type', 'category', 'show_on_homepage', 'is_active', 'created_at')
    list_editable = ('show_on_homepage', 'is_active')
    search_fields = ('service_name', 'service_type')
    readonly_fields = ('created_at', 'updated_at')


@admin.register(OriginCountry)
class OriginCountryAdmin(admin.ModelAdmin):
    list_display = ('name', 'country_code', 'slug', 'destination_code', 'service_label', 'service', 'display_order', 'is_active')
    list_filter = ('is_active', 'destination_code')
    search_fields = ('name', 'country_code', 'service_label', 'slug', 'page_title')
    ordering = ('display_order', 'name')
    list_editable = ('display_order', 'is_active')
    prepopulated_fields = {'slug': ('name',)}
    autocomplete_fields = ('service',)
    readonly_fields = ('created_at', 'updated_at')


@admin.register(OriginCountryVisaOption)
class OriginCountryVisaOptionAdmin(admin.ModelAdmin):
    list_display = ('label', 'origin_country', 'service', 'fee', 'display_order', 'is_active')
    list_filter = ('is_active', 'service__service_type')
    search_fields = ('label', 'origin_country__name', 'origin_country__country_code')
    ordering = ('origin_country', 'display_order', 'id')
    autocomplete_fields = ('origin_country', 'service')
    list_editable = ('display_order', 'is_active')
    readonly_fields = ('created_at', 'updated_at')


@admin.register(HomepageModule)
class HomepageModuleAdmin(admin.ModelAdmin):
    list_display = ('label', 'key', 'display_order', 'is_active')
    list_filter = ('is_active',)
    search_fields = ('label', 'key')
    ordering = ('display_order', 'id')
    list_editable = ('display_order', 'is_active')
    readonly_fields = ('created_at', 'updated_at')


@admin.register(HomepageSettings)
class HomepageSettingsAdmin(admin.ModelAdmin):
    list_display = ('pricing_preview_count', 'pricing_title', 'updated_at')
    readonly_fields = ('updated_at',)

    def has_add_permission(self, request):
        return not HomepageSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(MailCredential)
class MailCredentialAdmin(admin.ModelAdmin):
    list_display = ('label', 'email', 'routing_key', 'is_default', 'is_active', 'smtp_host', 'smtp_port', 'updated_at')
    list_filter = ('routing_key', 'is_default', 'is_active')
    search_fields = ('label', 'email', 'smtp_host')
    readonly_fields = ('password_encrypted', 'created_at', 'updated_at')
    list_editable = ('is_default', 'is_active')


class CityInline(admin.TabularInline):
    model = City
    extra = 0
    fields = ('name', 'slug', 'display_order', 'is_active')
    prepopulated_fields = {'slug': ('name',)}
    show_change_link = True


class CountryServiceOfferingInline(admin.TabularInline):
    model = CountryServiceOffering
    extra = 0
    autocomplete_fields = ('service',)
    fields = (
        'service', 'govt_fee', 'service_fee', 'audit_fee', 'processing_time', 'validity',
        'is_popular', 'display_order', 'is_active',
    )


class CityServiceOfferingInline(admin.TabularInline):
    model = CityServiceOffering
    extra = 1
    autocomplete_fields = ('service',)
    fields = (
        'service', 'govt_fee', 'service_fee', 'processing_time', 'validity',
        'is_popular', 'display_order', 'is_active',
    )


@admin.register(Country)
class CountryAdmin(admin.ModelAdmin):
    list_display = ('name', 'slug', 'currency_code', 'currency_symbol', 'display_order', 'is_active')
    list_filter = ('is_active',)
    search_fields = ('name', 'slug', 'currency_code')
    ordering = ('display_order', 'name')
    list_editable = ('display_order', 'is_active')
    prepopulated_fields = {'slug': ('name',)}
    readonly_fields = ('created_at', 'updated_at')
    inlines = (CityInline, CountryServiceOfferingInline)


@admin.register(City)
class CityAdmin(admin.ModelAdmin):
    list_display = ('name', 'slug', 'country', 'display_order', 'is_active')
    list_filter = ('is_active', 'country')
    search_fields = ('name', 'slug', 'country__name')
    ordering = ('country', 'display_order', 'name')
    list_editable = ('display_order', 'is_active')
    prepopulated_fields = {'slug': ('name',)}
    autocomplete_fields = ('country',)
    readonly_fields = ('created_at', 'updated_at')
    inlines = (CityServiceOfferingInline,)


@admin.register(CountryServiceOffering)
class CountryServiceOfferingAdmin(admin.ModelAdmin):
    list_display = (
        'country', 'service', 'govt_fee', 'service_fee', 'processing_time',
        'validity', 'is_popular', 'is_active', 'display_order',
    )
    list_filter = ('is_active', 'is_popular', 'country')
    search_fields = ('country__name', 'service__service_name', 'service__service_type')
    autocomplete_fields = ('country', 'service')
    ordering = ('country', 'display_order', 'id')
    readonly_fields = ('created_at', 'updated_at')


@admin.register(CityServiceOffering)
class CityServiceOfferingAdmin(admin.ModelAdmin):
    list_display = (
        'city', 'service', 'govt_fee', 'service_fee', 'processing_time',
        'validity', 'is_popular', 'is_active', 'display_order',
    )
    list_filter = ('is_active', 'is_popular', 'city__country')
    search_fields = ('city__name', 'service__service_name', 'service__service_type')
    autocomplete_fields = ('city', 'service')
    ordering = ('city', 'display_order', 'id')
    readonly_fields = ('created_at', 'updated_at')

    def get_changeform_initial_data(self, request):
        initial = super().get_changeform_initial_data(request)
        city_id = request.GET.get('city')
        service_id = request.GET.get('service')
        if not city_id or not service_id:
            return initial
        try:
            city = City.objects.select_related('country').get(pk=city_id)
            parent = CountryServiceOffering.objects.filter(
                country_id=city.country_id,
                service_id=service_id,
            ).first()
        except (City.DoesNotExist, ValueError, TypeError):
            return initial
        if not parent:
            return initial
        initial.update(
            {
                'city': city.pk,
                'service': parent.service_id,
                'govt_fee': parent.govt_fee,
                'service_fee': parent.service_fee,
                'processing_time': parent.processing_time,
                'validity': parent.validity,
                'is_popular': parent.is_popular,
            }
        )
        return initial


@admin.register(FeePlan)
class FeePlanAdmin(admin.ModelAdmin):
    list_display = ('label', 'plan_code', 'service', 'fee', 'is_default', 'is_active', 'display_order')
    list_filter = ('is_default', 'is_active', 'service__service_type')
    search_fields = ('label', 'plan_code', 'service__service_name')
    ordering = ('service', 'display_order', 'id')


@admin.register(DocumentRequirement)
class DocumentRequirementAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "code",
        "service",
        "is_mandatory",
        "max_file_size_mb",
        "show_when_question_code",
        "display_order",
        "is_active",
    )
    list_filter = ("is_mandatory", "is_active", "service__service_type")
    search_fields = ("name", "code", "service__service_name", "show_when_question_code")
    ordering = ("service", "display_order", "id")
    readonly_fields = ("created_at", "updated_at")

@admin.register(ServiceQuestion)
class ServiceQuestionAdmin(admin.ModelAdmin):
    list_display = ('label', 'code', 'service', 'question_type', 'is_required', 'display_order', 'is_active')
    list_filter = ('question_type', 'is_required', 'is_active', 'service__service_type')
    search_fields = ('label', 'code', 'service__service_name')
    ordering = ('service', 'display_order', 'id')
    readonly_fields = ('created_at', 'updated_at')


@admin.register(ServiceReminder)
class ServiceReminderAdmin(admin.ModelAdmin):
    list_display = ('title', 'service', 'delay_days', 'is_active', 'display_order', 'updated_at')
    list_filter = ('is_active', 'service__service_type')
    search_fields = ('title', 'email_subject', 'service__service_name')
    ordering = ('service', 'display_order', 'id')
    readonly_fields = ('created_at', 'updated_at')


@admin.register(ServiceReminderSendLog)
class ServiceReminderSendLogAdmin(admin.ModelAdmin):
    list_display = ('reminder', 'application', 'sent_at')
    list_filter = ('sent_at', 'reminder__service__service_type')
    search_fields = ('application__reference_number', 'reminder__title')
    ordering = ('-sent_at',)
    readonly_fields = ('sent_at',)


@admin.register(Application)
class ApplicationAdmin(admin.ModelAdmin):
    class ApplicationAdminForm(forms.ModelForm):
        quoted_fee = forms.DecimalField(required=False, label="Set Quote Fee (£)", decimal_places=2, max_digits=10)

        class Meta:
            model = Application
            fields = "__all__"

    form = ApplicationAdminForm
    list_display = ('reference_number', 'user', 'service', 'application_status', 'quote_status', 'quoted_fee', 'application_date')
    list_filter = ('application_status', 'quote_status', 'service', 'application_date')
    search_fields = ('reference_number', 'user__email')
    readonly_fields = ('created_at', 'updated_at', 'reference_number')

    def save_model(self, request, obj, form, change):
        previous_quoted_fee = None
        if change and obj.pk:
            previous_quoted_fee = (
                Application.objects.filter(pk=obj.pk)
                .values_list("quoted_fee", flat=True)
                .first()
            )

        is_passport_case = (getattr(getattr(obj, "service", None), "service_type", "") or "").strip().lower() == "passport_renewal"
        quote_was_updated = previous_quoted_fee != obj.quoted_fee and obj.quoted_fee is not None

        if is_passport_case and obj.quoted_fee is not None:
            obj.quote_status = "QUOTED"

        super().save_model(request, obj, form, change)

        if is_passport_case and quote_was_updated:
            send_passport_quote_dashboard_email(obj)


@admin.register(MiscCharge)
class MiscChargeAdmin(admin.ModelAdmin):
    list_display = ("id", "application", "description", "amount_pence", "status", "sent_at", "paid_at", "created_at")
    list_filter = ("status", "created_at")
    search_fields = ("description", "application__reference_number", "application__user__email")
    readonly_fields = ("created_at", "updated_at", "sent_at", "paid_at", "stripe_session_id")


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = ('document_type', 'application', 'verification_status', 'upload_date')
    list_filter = ('document_type', 'verification_status', 'upload_date')
    search_fields = ('application__reference_number', 'document_name')
    readonly_fields = ('created_at', 'updated_at', 'upload_date')


@admin.register(DocumentDeletionRequest)
class DocumentDeletionRequestAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'reference_number',
        'customer_email',
        'service_name',
        'status',
        'requested_at',
        'reviewed_by_name',
        'executed_at',
    )
    list_filter = ('status', 'service_type', 'requested_at')
    search_fields = ('reference_number', 'file_number', 'customer_email', 'service_name')
    readonly_fields = ('requested_at', 'updated_at', 'executed_at', 'reviewed_at', 'last_staff_notified_at')


@admin.register(AuditReport)
class AuditReportAdmin(admin.ModelAdmin):
    list_display = ('application', 'audit_status', 'overall_status', 'audit_date')
    list_filter = ('audit_status', 'overall_status', 'created_at')
    search_fields = ('application__reference_number',)
    readonly_fields = ('created_at', 'updated_at')


@admin.register(AuditFinding)
class AuditFindingAdmin(admin.ModelAdmin):
    list_display = ('finding_type', 'audit_report', 'priority', 'resolved')
    list_filter = ('finding_type', 'priority', 'resolved', 'created_at')
    search_fields = ('audit_report__application__reference_number',)
    readonly_fields = ('created_at', 'updated_at')


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ('order_number', 'application', 'final_amount', 'order_status', 'created_at')
    list_filter = ('order_status', 'created_at')
    search_fields = ('order_number', 'application__reference_number')
    readonly_fields = ('created_at', 'updated_at')


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ('transaction_id', 'order', 'amount', 'payment_status', 'payment_date')
    list_filter = ('payment_status', 'payment_method', 'payment_date')
    search_fields = ('transaction_id', 'order__order_number')
    readonly_fields = ('created_at', 'updated_at')


@admin.register(SupportTicket)
class SupportTicketAdmin(admin.ModelAdmin):
    list_display = ('ticket_number', 'user', 'category', 'priority', 'ticket_status', 'created_at')
    list_filter = ('ticket_status', 'category', 'priority', 'created_at')
    search_fields = ('ticket_number', 'user__email', 'subject')
    readonly_fields = ('created_at', 'updated_at')


@admin.register(Testimonial)
class TestimonialAdmin(admin.ModelAdmin):
    list_display = ('author_name', 'rating', 'is_approved', 'created_at')
    list_filter = ('is_approved', 'rating', 'created_at')
    search_fields = ('author_name', 'testimonial_text')
    readonly_fields = ('created_at', 'approved_at')


# ============================================
# HIGH PRIORITY MODELS
# ============================================

@admin.register(Lead)
class LeadAdmin(admin.ModelAdmin):
    list_display = ('full_name', 'email', 'service_interested', 'source', 'status', 'created_at')
    list_filter = ('service_interested', 'source', 'status', 'created_at')
    search_fields = ('full_name', 'email', 'phone')
    readonly_fields = ('created_at', 'updated_at')


@admin.register(Task)
class TaskAdmin(admin.ModelAdmin):
    list_display = ('application', 'task_type', 'assigned_to', 'status', 'priority', 'deadline')
    list_filter = ('task_type', 'status', 'priority', 'is_sla_breached')
    search_fields = ('application__reference_number', 'assigned_to__email')
    readonly_fields = ('created_at', 'updated_at')


@admin.register(InternalChat)
class InternalChatAdmin(admin.ModelAdmin):
    list_display = ('application', 'sent_by', 'is_actionable', 'created_at')
    list_filter = ('is_actionable', 'created_at')
    search_fields = ('application__reference_number', 'sent_by__email', 'message_text')
    readonly_fields = ('created_at', 'updated_at')


@admin.register(ActivityLog)
class ActivityLogAdmin(admin.ModelAdmin):
    list_display = ('action_type', 'entity_type', 'user', 'failed_login_attempt', 'created_at')
    list_filter = ('action_type', 'entity_type', 'failed_login_attempt', 'created_at')
    search_fields = ('user__email', 'ip_address')
    readonly_fields = ('created_at',)


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ('invoice_number', 'order', 'amount', 'currency', 'status', 'created_at')
    list_filter = ('status', 'currency', 'created_at')
    search_fields = ('invoice_number', 'order__order_number')
    readonly_fields = ('created_at', 'updated_at', 'issue_date')


# ============================================
# MEDIUM PRIORITY MODELS
# ============================================

@admin.register(SLAPolicy)
class SLAPolicyAdmin(admin.ModelAdmin):
    list_display = ('stage_name', 'target_hours', 'warning_hours', 'is_active')
    list_filter = ('is_active', 'stage_name')
    readonly_fields = ('created_at', 'updated_at')


@admin.register(ComplianceRecord)
class ComplianceRecordAdmin(admin.ModelAdmin):
    list_display = ('user', 'consent_type', 'status', 'consent_captured', 'created_at')
    list_filter = ('consent_type', 'status', 'created_at')
    search_fields = ('user__email',)
    readonly_fields = ('created_at', 'updated_at')


@admin.register(TeamPerformance)
class TeamPerformanceAdmin(admin.ModelAdmin):
    list_display = ('user', 'report_date', 'tasks_completed', 'tasks_pending', 'accuracy_score')
    list_filter = ('report_period', 'report_date')
    search_fields = ('user__email',)
    readonly_fields = ('created_at',)


@admin.register(WorkflowStage)
class WorkflowStageAdmin(admin.ModelAdmin):
    list_display = ('application', 'stage_name', 'entered_date', 'exited_date', 'duration_hours')
    list_filter = ('stage_name', 'entered_date')
    search_fields = ('application__reference_number',)
    readonly_fields = ('created_at', 'entered_date')


# ============================================
# LOW PRIORITY MODELS
# ============================================

@admin.register(Vendor)
class VendorAdmin(admin.ModelAdmin):
    list_display = ('vendor_name', 'contact_email', 'commission_percentage', 'is_active')
    list_filter = ('is_active', 'created_at')
    search_fields = ('vendor_name', 'contact_email')
    readonly_fields = ('created_at', 'updated_at')


@admin.register(PartnerReferral)
class PartnerReferralAdmin(admin.ModelAdmin):
    list_display = ('vendor', 'application', 'commission_amount', 'status', 'created_at')
    list_filter = ('status', 'created_at')
    search_fields = ('vendor__vendor_name', 'application__reference_number')
    readonly_fields = ('created_at', 'updated_at')


@admin.register(Contact)
class ContactAdmin(admin.ModelAdmin):
    list_display = ('full_name', 'email', 'current_country', 'preferred_communication_channel', 'is_verified')
    list_filter = ('is_verified', 'current_country', 'created_at')
    search_fields = ('full_name', 'email', 'phone')
    readonly_fields = ('created_at', 'updated_at')
