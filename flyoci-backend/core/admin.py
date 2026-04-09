from django.contrib import admin
from .models import (
    User, Service, Application, Document, AuditReport,
    AuditFinding, Order, Payment, SupportTicket, Testimonial,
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


@admin.register(Service)
class ServiceAdmin(admin.ModelAdmin):
    list_display = ('service_name', 'service_type', 'base_fee', 'government_fee', 'total_fee', 'is_active')
    list_filter = ('service_type', 'is_active', 'created_at')
    search_fields = ('service_name',)
    readonly_fields = ('created_at', 'updated_at')


@admin.register(Application)
class ApplicationAdmin(admin.ModelAdmin):
    list_display = ('reference_number', 'user', 'service', 'application_status', 'application_date')
    list_filter = ('application_status', 'service', 'application_date')
    search_fields = ('reference_number', 'user__email')
    readonly_fields = ('created_at', 'updated_at', 'reference_number')


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = ('document_type', 'application', 'verification_status', 'upload_date')
    list_filter = ('document_type', 'verification_status', 'upload_date')
    search_fields = ('application__reference_number', 'document_name')
    readonly_fields = ('created_at', 'updated_at', 'upload_date')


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
