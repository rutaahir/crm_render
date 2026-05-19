from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase

from rest_framework.test import APIRequestFactory

from core.models import AdminAlert, Application, Document, EasyFlyBooking, Service, StaffAuditLog, StaffUser, User
from core.views import AdminAlertListAPIView, EasyFlyBookingDetailAPIView, EasyFlyBookingListAPIView, _create_document_quality_warning


class NotificationBehaviorTests(TestCase):
    def test_ops_manager_does_not_receive_login_activity_notifications(self):
        ops_manager = StaffUser.objects.create(
            full_name="Ops Manager",
            username="ops.manager",
            password="unused",
            role="ops_manager",
        )
        staff_member = StaffUser.objects.create(
            full_name="Support Agent",
            username="support.agent",
            password="unused",
            role="support_agent",
        )

        AdminAlert.objects.create(
            key="payment:pending:fo-202604-00010",
            alert_type="payment_pending",
            severity="high",
            status="open",
            title="Payment pending",
            message="Payment pending for FO-202604-00010.",
            source_reference="FO-202604-00010",
            metadata={"notify_roles": ["ops_manager"]},
        )
        StaffAuditLog.objects.create(
            staff_user=staff_member,
            action="login_success",
            target="username:support.agent|status:success",
        )
        StaffAuditLog.objects.create(
            staff_user=staff_member,
            action="login_failed",
            target="username:support.agent|status:failed",
        )
        StaffAuditLog.objects.create(
            staff_user=staff_member,
            action="account_locked",
            target="username:support.agent|status:locked",
        )

        request = SimpleNamespace(user=ops_manager)
        with patch("core.views._refresh_system_admin_alerts", return_value=None):
            response = AdminAlertListAPIView().get(request)

        self.assertEqual(response.status_code, 200)
        notifications = response.data["data"]["notifications"]
        notification_types = [item["type"] for item in notifications]
        self.assertIn("payment_pending", notification_types)
        self.assertNotIn("login_success", notification_types)
        self.assertNotIn("login_failed", notification_types)
        self.assertNotIn("account_locked", notification_types)

    def test_document_quality_warning_is_upserted_per_case_reference(self):
        service = Service.objects.create(
            service_name="OCI Renewal",
            description="OCI renewal service",
            base_fee=10,
            government_fee=0,
            total_fee=10,
            service_type="oci_renewal",
        )
        user = User.objects.create(
            email="customer@example.com",
            first_name="Test",
            last_name="Customer",
        )
        application = Application.objects.create(
            user=user,
            service=service,
            reference_number="FO-202604-00010",
        )
        first_document = Document.objects.create(
            application=application,
            document_type="passport",
            document_name="Passport page 1",
        )
        second_document = Document.objects.create(
            application=application,
            document_type="passport",
            document_name="Passport page 2",
        )

        _create_document_quality_warning(application, first_document, ["blurry"])
        _create_document_quality_warning(application, second_document, ["poor_quality"])

        alert = AdminAlert.objects.get(key="quality:FO-202604-00010")
        self.assertEqual(AdminAlert.objects.filter(key="quality:FO-202604-00010").count(), 1)
        self.assertEqual(alert.status, "open")
        self.assertEqual(alert.source_reference, "FO-202604-00010")
        self.assertEqual(alert.metadata["document_id"], second_document.id)
        self.assertEqual(alert.metadata["issues"], ["poor_quality"])
        self.assertEqual(alert.occurrences, 2)


class EasyFlyBookingApiTests(TestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.admin = StaffUser.objects.create(
            full_name="Admin",
            username="easyfly.admin",
            password="unused",
            role="admin",
        )

    def test_list_returns_easyfly_bookings(self):
        booking = EasyFlyBooking.objects.create(
            sr_no="EF-TEST-1",
            supplier="Test Supplier",
            invoice_number="INV-TEST-1",
            pnr="TST123",
            pax_name="Test Pax",
            airline_code="AI",
            dep_date=date(2026, 5, 19),
            return_date=date(2026, 5, 20),
            amount_paid=1000,
            amount_received=1200,
            amount_due=0,
            refund_status="none",
            schedule_change="minor",
            payment_mode="card",
            docs_invoice=True,
            docs_atol=False,
            docs_passport=True,
            created_by_staff_id=self.admin.id,
        )

        request = self.factory.get("/admin/easyfly/bookings/")
        request.user = self.admin
        response = EasyFlyBookingListAPIView().get(request)

        self.assertEqual(response.status_code, 200)
        rows = response.data["data"]
        self.assertTrue(any(row["sr_no"] == booking.sr_no for row in rows))

    def test_detail_patch_updates_easyfly_booking(self):
        booking = EasyFlyBooking.objects.create(
            sr_no="EF-TEST-2",
            supplier="Test Supplier",
            invoice_number="INV-TEST-2",
            pnr="TST456",
            pax_name="Test Pax 2",
            airline_code="UK",
            dep_date=date(2026, 5, 19),
            return_date=date(2026, 5, 21),
            amount_paid=2000,
            amount_received=1800,
            amount_due=200,
            refund_status="pending",
            schedule_change="major",
            payment_mode="bank_transfer",
            docs_invoice=True,
            docs_atol=True,
            docs_passport=False,
            created_by_staff_id=self.admin.id,
        )

        request = self.factory.patch(
            f"/admin/easyfly/bookings/{booking.id}/",
            {
                "is_youth_category": True,
                "deposit_type": "home",
                "receipt_received": True,
                "refund_status": "credit_note",
                "refund_received_from_supplier": True,
                "given_to_customer": True,
                "schedule_change": "minor",
                "is_reissued": True,
            },
            format="json",
        )
        request.user = self.admin
        response = EasyFlyBookingDetailAPIView().patch(request, booking.id)

        self.assertEqual(response.status_code, 200)
        booking.refresh_from_db()
        self.assertTrue(booking.is_youth_category)
        self.assertEqual(booking.deposit_type, "home")
        self.assertTrue(booking.receipt_received)
        self.assertEqual(booking.refund_status, "credit_note")
        self.assertTrue(booking.refund_received_from_supplier)
        self.assertTrue(booking.given_to_customer)
        self.assertEqual(booking.schedule_change, "minor")
        self.assertTrue(booking.is_reissued)