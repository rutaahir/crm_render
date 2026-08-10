"""Tests for case routing, pipeline visibility, and stage/task alignment."""

from datetime import timedelta

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIRequestFactory

from core.models import Application, Document, Service, StaffLeave, StaffUser, Task, TaskRoutingRule, User
from core.services.task_routing_service import (
    backfill_unassigned_tasks_for_rule,
    find_matching_routing_rule,
    resolve_routed_staff,
)
from core.views import ApplicationListCreateAPIView


class CaseRoutingAndPipelineTests(TestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.service = Service.objects.create(
            service_name="1 year e-Visa Test",
            description="evisa",
            base_fee=10,
            government_fee=0,
            total_fee=10,
            service_type="evisa_1year",
        )
        self.customer = User.objects.create(
            email="route-customer@example.com",
            first_name="Route",
            last_name="Customer",
        )
        self.admin = StaffUser.objects.create(
            full_name="Admin",
            username="route.admin",
            password="unused",
            role="admin",
        )
        self.juhi = StaffUser.objects.create(
            full_name="juhi",
            username="route.juhi",
            password="unused",
            role="ops_manager",
        )
        self.gargi = StaffUser.objects.create(
            full_name="gargi",
            username="route.gargi",
            password="unused",
            role="reviewer",
        )
        self.app = Application.objects.create(
            user=self.customer,
            service=self.service,
            reference_number="FO-EV-TEST-0001",
            file_number="FO-EV-TEST-0001",
            magic_link_token="tok-test-0001",
            case_type="evisa",
            fee_plan_code="standard",
            payment_confirmed=True,
            payment_confirmed_at=timezone.now(),
            current_stage="docs_received",
            application_status="under_review",
            kanban_stage="FORM_FILLING",
        )
        Document.objects.create(
            application=self.app,
            document_type="passport",
            file_path="/tmp/passport.pdf",
            document_name="passport.pdf",
        )

    def test_routing_rule_matches_service_and_case_type(self):
        rule = TaskRoutingRule.objects.create(
            staff=self.juhi,
            service=self.service,
            case_type="evisa",
            auto_assign=True,
            is_active=True,
            express_mode="any",
        )
        matched = find_matching_routing_rule(self.app, task_type="document_review")
        self.assertIsNotNone(matched)
        self.assertEqual(matched.id, rule.id)
        routed = resolve_routed_staff(self.app, task_type="document_review")
        self.assertEqual(routed.id, self.juhi.id)

    def test_routing_skips_staff_on_full_day_leave(self):
        TaskRoutingRule.objects.create(
            staff=self.gargi,
            service=self.service,
            case_type="evisa",
            auto_assign=True,
            is_active=True,
        )
        StaffLeave.objects.create(
            staff=self.gargi,
            date=timezone.localdate(),
            leave_type="full_day",
        )
        self.assertIsNone(resolve_routed_staff(self.app, task_type="document_review"))

    def test_backfill_assigns_matching_unassigned_tasks(self):
        rule = TaskRoutingRule.objects.create(
            staff=self.juhi,
            service=self.service,
            case_type="evisa",
            auto_assign=True,
            is_active=True,
        )
        task = Task.objects.create(
            application=self.app,
            assigned_staff=None,
            task_type="document_review",
            description="Review docs",
            status="new",
            priority="high",
            deadline=timezone.now() + timedelta(hours=24),
        )
        result = backfill_unassigned_tasks_for_rule(rule)
        task.refresh_from_db()
        self.assertEqual(result["assigned_count"], 1)
        self.assertEqual(task.assigned_staff_id, self.juhi.id)

    def test_paid_open_document_review_stage_is_review_pending(self):
        Task.objects.create(
            application=self.app,
            assigned_staff=None,
            task_type="document_review",
            description="Review docs",
            status="new",
            priority="high",
            deadline=timezone.now() + timedelta(hours=24),
        )
        stage = ApplicationListCreateAPIView.resolve_kanban_stage_for_app(self.app)
        self.assertEqual(stage, "REVIEW_PENDING")

    def test_reviewer_pipeline_only_sees_assigned_applications(self):
        other_app = Application.objects.create(
            user=self.customer,
            service=self.service,
            reference_number="FO-EV-TEST-0002",
            file_number="FO-EV-TEST-0002",
            magic_link_token="tok-test-0002",
            case_type="evisa",
            payment_confirmed=True,
            current_stage="paid",
            application_status="under_review",
        )
        Task.objects.create(
            application=self.app,
            assigned_staff=self.gargi,
            task_type="document_review",
            description="Gargi task",
            status="new",
            priority="high",
            deadline=timezone.now() + timedelta(hours=24),
        )
        Task.objects.create(
            application=other_app,
            assigned_staff=self.juhi,
            task_type="document_review",
            description="Juhi task",
            status="new",
            priority="high",
            deadline=timezone.now() + timedelta(hours=24),
        )

        request = self.factory.get("/applications/")
        request.user = self.gargi
        response = ApplicationListCreateAPIView().get(request)
        self.assertEqual(response.status_code, 200)
        refs = [row.get("reference_number") for row in response.data["data"]]
        self.assertIn("FO-EV-TEST-0001", refs)
        self.assertNotIn("FO-EV-TEST-0002", refs)

    def test_admin_pipeline_sees_all_applications(self):
        Application.objects.create(
            user=self.customer,
            service=self.service,
            reference_number="FO-EV-TEST-0003",
            file_number="FO-EV-TEST-0003",
            magic_link_token="tok-test-0003",
            case_type="evisa",
        )
        request = self.factory.get("/applications/")
        request.user = self.admin
        response = ApplicationListCreateAPIView().get(request)
        self.assertEqual(response.status_code, 200)
        refs = [row.get("reference_number") for row in response.data["data"]]
        self.assertIn("FO-EV-TEST-0001", refs)
        self.assertIn("FO-EV-TEST-0003", refs)
