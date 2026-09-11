"""Miscellaneous charges — admin create/send + customer Stripe pay."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from html import escape

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.views import APIView

from core.auth import StaffJWTAuthentication
from core.currency_helper import to_major_units
from core.email_branding import format_email_money, get_frontend_base_url, render_email_html
from core.models import Application, MiscCharge, StaffUser, User
from core.services.email_delivery_log_service import send_tracked_email
from core.stripe_helper import (
    build_stripe_return_urls,
    create_stripe_checkout_session,
    retrieve_stripe_checkout_session,
    verify_stripe_checkout_session,
)
from core.views import (
    _audit_currency,
    _get_client_ip,
    _log_staff_audit_action,
    api_error,
    api_success,
    customer_application_q,
    get_or_create_core_user,
)


def _parse_amount_to_pence(raw) -> int | None:
    """Accept major units (12.50 / '12.50') or integer pence when key is amount_pence."""
    if raw is None or raw == "":
        return None
    try:
        value = Decimal(str(raw).strip().replace(",", ""))
    except (InvalidOperation, ValueError, TypeError):
        return None
    if value <= 0:
        return None
    return int((value * 100).quantize(Decimal("1")))


def _customer_name(application: Application) -> str:
    user = getattr(application, "user", None)
    if not user:
        return "Customer"
    return (
        f"{getattr(user, 'first_name', '')} {getattr(user, 'last_name', '')}".strip()
        or (getattr(user, "email", "") or "Customer")
    )


def _serialize_misc_charge(charge: MiscCharge) -> dict:
    application = charge.application
    service = getattr(application, "service", None)
    user = getattr(application, "user", None)
    currency = _audit_currency()
    amount_major = to_major_units(charge.amount_pence or 0, currency)
    return {
        "id": charge.id,
        "application_id": application.id if application else None,
        "reference_number": getattr(application, "reference_number", "") or "",
        "file_number": getattr(application, "file_number", "") or "",
        "customer_name": _customer_name(application) if application else "",
        "customer_email": (getattr(user, "email", "") or "") if user else "",
        "service_id": getattr(service, "id", None),
        "service_name": getattr(service, "service_name", "") or "",
        "service_type": getattr(service, "service_type", "") or "",
        "pricing_country_slug": getattr(application, "pricing_country_slug", "") or "",
        "description": charge.description,
        "amount_pence": charge.amount_pence,
        "amount_major": str(amount_major),
        "currency": currency,
        "status": charge.status,
        "created_by_id": charge.created_by_id,
        "sent_at": charge.sent_at.isoformat() if charge.sent_at else None,
        "paid_at": charge.paid_at.isoformat() if charge.paid_at else None,
        "stripe_session_id": charge.stripe_session_id or "",
        "created_at": charge.created_at.isoformat() if charge.created_at else None,
        "updated_at": charge.updated_at.isoformat() if charge.updated_at else None,
    }


def _resolve_created_by_user(request) -> User | None:
    """Map staff email to a core User when possible; otherwise leave null."""
    staff = request.user
    email = (getattr(staff, "email", "") or "").strip()
    if not email:
        return None
    return User.objects.filter(email__iexact=email).first()


def _staff_gate(request):
    if not isinstance(request.user, StaffUser) and not getattr(request.user, "is_staff", False):
        return api_error("Access denied for your role", error_code="FORBIDDEN", http_status=status.HTTP_403_FORBIDDEN)
    return None


def send_misc_charge_email(charge: MiscCharge) -> bool:
    application = charge.application
    recipient = (getattr(application.user, "email", "") or "").strip()
    if not recipient:
        return False

    frontend_base = get_frontend_base_url()
    reference = (application.reference_number or "").strip()
    file_number = (application.file_number or reference or "").strip() or "—"
    service = getattr(application, "service", None)
    service_name = (
        (getattr(service, "service_name", None) or getattr(service, "service_type", None) or "")
        .strip()
        or "—"
    )
    currency = _audit_currency()
    amount_label = format_email_money(to_major_units(charge.amount_pence or 0, currency), currency=currency)
    customer_name = _customer_name(application)
    dashboard_link = (
        f"{frontend_base}/dashboard/document-audit"
        f"?reference={reference}&resume=1&focusCharge={charge.id}"
        if reference
        else f"{frontend_base}/dashboard"
    )
    description = (charge.description or "").strip() or "Miscellaneous charge"

    plain = (
        f"Hi {customer_name},\n\n"
        f"A new charge has been added to your FlyOCI application.\n\n"
        f"Reference: {reference}\n"
        f"File number: {file_number}\n"
        f"Service: {service_name}\n"
        f"Description: {description}\n"
        f"Amount: {amount_label}\n\n"
        f"Please complete payment here:\n{dashboard_link}\n\n"
        "FlyOCI"
    )
    body_html = f"""
        <p>Hi {escape(customer_name)},</p>
        <p>A new charge has been added to your FlyOCI application.</p>
        <table cellpadding="0" cellspacing="0" style="width:100%;margin:20px 0;border:1px solid #dce7f8;border-radius:12px;overflow:hidden;">
          <tr><td style="padding:12px 16px;background:#f7fbff;font-size:13px;color:#627d98;width:42%;">Reference</td><td style="padding:12px 16px;font-size:15px;font-weight:700;color:#041020;">{escape(reference)}</td></tr>
          <tr><td style="padding:12px 16px;background:#f7fbff;font-size:13px;color:#627d98;border-top:1px solid #e8f0f8;">File number</td><td style="padding:12px 16px;font-size:15px;font-weight:600;color:#041020;border-top:1px solid #e8f0f8;">{escape(file_number)}</td></tr>
          <tr><td style="padding:12px 16px;background:#f7fbff;font-size:13px;color:#627d98;border-top:1px solid #e8f0f8;">Service</td><td style="padding:12px 16px;font-size:15px;font-weight:600;color:#041020;border-top:1px solid #e8f0f8;">{escape(service_name)}</td></tr>
          <tr><td style="padding:12px 16px;background:#f7fbff;font-size:13px;color:#627d98;border-top:1px solid #e8f0f8;">Description</td><td style="padding:12px 16px;font-size:14px;color:#334e68;border-top:1px solid #e8f0f8;">{escape(description)}</td></tr>
          <tr><td style="padding:12px 16px;background:#f7fbff;font-size:13px;color:#627d98;border-top:1px solid #e8f0f8;">Amount</td><td style="padding:12px 16px;font-size:18px;font-weight:800;color:#1c69dd;border-top:1px solid #e8f0f8;">{escape(amount_label)}</td></tr>
        </table>
        <p style="margin:0;font-size:13px;color:#627d98;">Click Pay Now to open the charge and complete payment.</p>
    """

    try:
        send_tracked_email(
            subject=f"FlyOCI — Payment required · {file_number} · {amount_label}",
            message=plain,
            recipient_list=[recipient],
            from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
            html_message=render_email_html(
                "Payment required",
                body_html,
                cta_label="Pay Now",
                cta_url=dashboard_link,
            ),
            fail_silently=not settings.DEBUG,
            recipient_type="user",
            context_label="misc_charge",
            application_reference=reference,
            triggered_by="staff",
        )
    except Exception:
        return False
    return True


class AdminApplicationMiscChargeCreateAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, application_id):
        denied = _staff_gate(request)
        if denied:
            return denied

        application = (
            Application.objects.filter(id=application_id).select_related("service", "user").first()
        )
        if not application:
            return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        description = str(request.data.get("description", "")).strip()
        if not description:
            return api_error("description is required.", error_code="VALIDATION_ERROR")

        if request.data.get("amount_pence") not in (None, ""):
            try:
                amount_pence = int(request.data.get("amount_pence"))
            except (TypeError, ValueError):
                return api_error("amount_pence must be a positive integer.", error_code="VALIDATION_ERROR")
        else:
            amount_pence = _parse_amount_to_pence(request.data.get("amount") or request.data.get("amount_major"))

        if not amount_pence or amount_pence <= 0:
            return api_error("A positive amount is required.", error_code="VALIDATION_ERROR")

        charge = MiscCharge.objects.create(
            application=application,
            description=description[:500],
            amount_pence=amount_pence,
            status="draft",
            created_by=_resolve_created_by_user(request),
        )

        _log_staff_audit_action(
            staff_user=request.user if isinstance(request.user, StaffUser) else None,
            action="misc_charge_created",
            target=f"reference:{application.reference_number}|charge:{charge.id}|pence:{amount_pence}",
            ip_address=_get_client_ip(request),
        )

        return api_success(
            "Miscellaneous charge created.",
            _serialize_misc_charge(charge),
            http_status=status.HTTP_201_CREATED,
        )


class AdminMiscChargeListAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        denied = _staff_gate(request)
        if denied:
            return denied

        qs = MiscCharge.objects.select_related(
            "application",
            "application__user",
            "application__service",
            "created_by",
        ).all()

        status_filter = str(request.query_params.get("status", "")).strip().lower()
        if status_filter and status_filter != "all":
            qs = qs.filter(status=status_filter)

        date_from = str(request.query_params.get("date_from", "")).strip()
        date_to = str(request.query_params.get("date_to", "")).strip()
        if date_from:
            qs = qs.filter(created_at__date__gte=date_from)
        if date_to:
            qs = qs.filter(created_at__date__lte=date_to)

        service = str(request.query_params.get("service", "")).strip()
        if service:
            if service.isdigit():
                qs = qs.filter(application__service_id=int(service))
            else:
                qs = qs.filter(
                    Q(application__service__service_type__iexact=service)
                    | Q(application__service__service_name__icontains=service)
                )

        country = str(request.query_params.get("country", "")).strip()
        if country:
            qs = qs.filter(application__pricing_country_slug__iexact=country)

        search = str(request.query_params.get("search", "")).strip()
        if search:
            qs = qs.filter(
                Q(application__reference_number__icontains=search)
                | Q(application__file_number__icontains=search)
                | Q(application__user__email__icontains=search)
                | Q(application__user__first_name__icontains=search)
                | Q(application__user__last_name__icontains=search)
                | Q(description__icontains=search)
            )

        application_id = str(request.query_params.get("application_id", "")).strip()
        if application_id.isdigit():
            qs = qs.filter(application_id=int(application_id))

        limit = min(max(int(request.query_params.get("limit") or 200), 1), 500)
        rows = [_serialize_misc_charge(charge) for charge in qs[:limit]]
        return api_success("Miscellaneous charges fetched.", {"charges": rows, "count": len(rows)})


class AdminMiscChargeSendAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, charge_id):
        denied = _staff_gate(request)
        if denied:
            return denied

        charge = (
            MiscCharge.objects.select_related("application", "application__user", "application__service")
            .filter(id=charge_id)
            .first()
        )
        if not charge:
            return api_error("Charge not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        if charge.status == "cancelled":
            return api_error("Cancelled charges cannot be sent.", error_code="INVALID_STATUS")
        if charge.status == "paid":
            return api_error("Paid charges cannot be sent.", error_code="ALREADY_PAID")

        if not send_misc_charge_email(charge):
            return api_error(
                "Failed to send charge email. Check SMTP settings and customer email.",
                error_code="SMTP_ERROR",
                http_status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        charge.status = "sent"
        charge.sent_at = timezone.now()
        charge.save(update_fields=["status", "sent_at", "updated_at"])

        _log_staff_audit_action(
            staff_user=request.user if isinstance(request.user, StaffUser) else None,
            action="misc_charge_sent",
            target=f"reference:{charge.application.reference_number}|charge:{charge.id}",
            ip_address=_get_client_ip(request),
        )

        return api_success("Charge email sent.", _serialize_misc_charge(charge))


class AdminMiscChargeCancelAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, charge_id):
        denied = _staff_gate(request)
        if denied:
            return denied

        charge = (
            MiscCharge.objects.select_related("application", "application__user", "application__service")
            .filter(id=charge_id)
            .first()
        )
        if not charge:
            return api_error("Charge not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        if charge.status == "paid":
            return api_error("Paid charges cannot be cancelled.", error_code="ALREADY_PAID")
        if charge.status == "cancelled":
            return api_success("Charge already cancelled.", _serialize_misc_charge(charge))

        charge.status = "cancelled"
        charge.save(update_fields=["status", "updated_at"])

        _log_staff_audit_action(
            staff_user=request.user if isinstance(request.user, StaffUser) else None,
            action="misc_charge_cancelled",
            target=f"reference:{charge.application.reference_number}|charge:{charge.id}",
            ip_address=_get_client_ip(request),
        )
        return api_success("Charge cancelled.", _serialize_misc_charge(charge))


class AdminMiscChargeMarkPaidAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, charge_id):
        denied = _staff_gate(request)
        if denied:
            return denied

        charge = (
            MiscCharge.objects.select_related("application", "application__user", "application__service")
            .filter(id=charge_id)
            .first()
        )
        if not charge:
            return api_error("Charge not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)
        if charge.status == "cancelled":
            return api_error("Cancelled charges cannot be marked paid.", error_code="INVALID_STATUS")
        if charge.status == "paid":
            return api_success("Charge already marked paid.", _serialize_misc_charge(charge))

        charge.status = "paid"
        charge.paid_at = timezone.now()
        charge.save(update_fields=["status", "paid_at", "updated_at"])

        _log_staff_audit_action(
            staff_user=request.user if isinstance(request.user, StaffUser) else None,
            action="misc_charge_marked_paid",
            target=f"reference:{charge.application.reference_number}|charge:{charge.id}",
            ip_address=_get_client_ip(request),
        )
        return api_success("Charge marked as paid.", _serialize_misc_charge(charge))


class CustomerApplicationMiscChargeListAPIView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, reference_number):
        core_user = get_or_create_core_user(request.user)
        application = (
            Application.objects.filter(customer_application_q(core_user), reference_number=reference_number)
            .select_related("service", "user")
            .first()
        )
        if not application:
            return api_error("Application not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        charges = (
            MiscCharge.objects.filter(application=application, status__in=["sent", "paid"])
            .select_related("application", "application__user", "application__service")
            .order_by("-created_at")
        )
        return api_success(
            "Miscellaneous charges fetched.",
            {"charges": [_serialize_misc_charge(c) for c in charges]},
        )


class MiscChargePaymentCreateOrderAPIView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    @transaction.atomic
    def post(self, request):
        core_user = get_or_create_core_user(request.user)
        try:
            charge_id = int(request.data.get("charge_id"))
        except (TypeError, ValueError):
            return api_error("charge_id is required.", error_code="VALIDATION_ERROR")

        charge = (
            MiscCharge.objects.select_related("application", "application__user", "application__service")
            .filter(id=charge_id)
            .first()
        )
        if not charge:
            return api_error("Charge not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        application = charge.application
        if not Application.objects.filter(customer_application_q(core_user), id=application.id).exists():
            return api_error("Charge not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        if charge.status == "cancelled":
            return api_error("This charge has been cancelled.", error_code="INVALID_STATUS")
        if charge.status == "paid":
            return api_error("This charge has already been paid.", error_code="ALREADY_PAID")
        if charge.status == "draft":
            return api_error("This charge has not been sent yet.", error_code="NOT_SENT")

        amount_minor = int(charge.amount_pence or 0)
        if amount_minor <= 0:
            return api_error("Charge amount is invalid.", error_code="INVALID_AMOUNT")

        currency = _audit_currency()
        reference_number = application.reference_number

        order_data = None
        if charge.stripe_session_id and charge.status == "sent":
            try:
                retrieved = retrieve_stripe_checkout_session(charge.stripe_session_id)
                if retrieved.get("url"):
                    order_data = {
                        **retrieved,
                        "amount": amount_minor,
                        "currency": currency,
                        "receipt": f"misc-{charge.id}-{reference_number}",
                    }
            except ValueError:
                order_data = None

        if not order_data:
            success_url, cancel_url = build_stripe_return_urls(
                "/dashboard/document-audit",
                reference_number=reference_number,
                extra_query={
                    "resume": "1",
                    "payment_kind": "misc_charge",
                    "focusCharge": str(charge.id),
                },
            )
            try:
                order_data = create_stripe_checkout_session(
                    amount_minor=amount_minor,
                    currency=currency,
                    product_name=f"FlyOCI — {charge.description[:80]}",
                    metadata={
                        "reference_number": reference_number,
                        "purpose": "misc_charge",
                        "charge_id": str(charge.id),
                    },
                    success_url=success_url,
                    cancel_url=cancel_url,
                    customer_email=core_user.email or getattr(application.user, "email", "") or "",
                )
            except ValueError as exc:
                return api_error(str(exc), error_code="PAYMENT_PROVIDER_ERROR", http_status=status.HTTP_502_BAD_GATEWAY)

            charge.stripe_session_id = order_data["id"]
            charge.save(update_fields=["stripe_session_id", "updated_at"])

        return api_success(
            "Miscellaneous charge payment order created.",
            {
                "order": order_data,
                "checkout_url": order_data.get("url"),
                "publishable_key": settings.STRIPE_PUBLISHABLE_KEY,
                "key_id": settings.STRIPE_PUBLISHABLE_KEY,
                "currency": currency,
                "amount_pence": amount_minor,
                "amount_major": str(to_major_units(amount_minor, currency)),
                "charge_id": charge.id,
                "reference_number": reference_number,
            },
            http_status=status.HTTP_201_CREATED,
        )


class MiscChargePaymentVerifyAPIView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    @transaction.atomic
    def post(self, request):
        core_user = get_or_create_core_user(request.user)
        try:
            charge_id = int(request.data.get("charge_id"))
        except (TypeError, ValueError):
            return api_error("charge_id is required.", error_code="VALIDATION_ERROR")

        stripe_session_id = str(request.data.get("stripe_session_id") or "").strip()
        reference_number = str(request.data.get("reference_number") or "").strip()
        if not stripe_session_id:
            return api_error("stripe_session_id is required.", error_code="VALIDATION_ERROR")

        charge = (
            MiscCharge.objects.select_related("application", "application__user", "application__service")
            .filter(id=charge_id)
            .first()
        )
        if not charge:
            return api_error("Charge not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        application = charge.application
        if not Application.objects.filter(customer_application_q(core_user), id=application.id).exists():
            return api_error("Charge not found.", error_code="NOT_FOUND", http_status=status.HTTP_404_NOT_FOUND)

        if reference_number and reference_number != application.reference_number:
            return api_error("Reference does not match this charge.", error_code="VALIDATION_ERROR")

        try:
            payment_data = verify_stripe_checkout_session(
                stripe_session_id,
                expected_reference=application.reference_number,
                expected_purpose="misc_charge",
            )
        except ValueError as exc:
            return api_error(str(exc), error_code="INVALID_SIGNATURE", http_status=status.HTTP_400_BAD_REQUEST)

        metadata = payment_data.get("metadata") or {}
        if str(metadata.get("charge_id") or "") and str(metadata.get("charge_id")) != str(charge.id):
            return api_error("Payment does not match this charge.", error_code="INVALID_SIGNATURE")

        if charge.status == "paid":
            return api_success("Charge already paid.", _serialize_misc_charge(charge))

        charge.status = "paid"
        charge.paid_at = timezone.now()
        charge.stripe_session_id = stripe_session_id
        charge.save(update_fields=["status", "paid_at", "stripe_session_id", "updated_at"])

        return api_success("Miscellaneous charge payment verified.", _serialize_misc_charge(charge))
