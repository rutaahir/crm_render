from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase

from core.models import AdminAlert, Application, Document, Service, StaffAuditLog, StaffUser, User
from core.views import AdminAlertListAPIView, _create_document_quality_warning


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