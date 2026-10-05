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

    def test_review_pending_closes_form_filling_and_creates_form_review(self):
        from core.services.task_completion_service import sync_workload_tasks_for_stage

        filling = Task.objects.create(
            application=self.app,
            assigned_staff=self.gargi,
            task_type="form_filling",
            description="Fill form",
            status="in_progress",
            priority="high",
            deadline=timezone.now() + timedelta(hours=24),
        )
        sync_workload_tasks_for_stage(
            self.app,
            stage_after="in_preparation",
            status_after="under_review",
            kanban_stage="REVIEW_PENDING",
            actor=self.gargi,
        )
        filling.refresh_from_db()
        self.assertEqual(filling.status, "completed")
        review = Task.objects.filter(
            application=self.app,
            task_type="form_review",
            status__in=["new", "in_progress", "blocked"],
        ).first()
        self.assertIsNotNone(review)
        self.assertEqual(review.assigned_staff_id, self.gargi.id)
        sync_workload_tasks_for_stage(
            self.app,
            stage_after="in_preparation",
            status_after="under_review",
            kanban_stage="REVIEW_PENDING",
            actor=self.gargi,
        )
        self.assertEqual(
            Task.objects.filter(application=self.app, task_type="form_review", status="new").count(),
            1,
        )

    def test_ready_for_submission_closes_form_review_and_creates_submission(self):
        from core.services.task_completion_service import sync_workload_tasks_for_stage

        review = Task.objects.create(
            application=self.app,
            assigned_staff=self.juhi,
            task_type="form_review",
            description="Review form",
            status="in_progress",
            priority="high",
            deadline=timezone.now() + timedelta(hours=24),
        )
        sync_workload_tasks_for_stage(
            self.app,
            stage_after="in_preparation",
            status_after="under_review",
            kanban_stage="READY_FOR_SUBMISSION",
            actor=self.admin,
        )
        review.refresh_from_db()
        self.assertEqual(review.status, "completed")
        submission = Task.objects.filter(
            application=self.app,
            task_type="submission",
            status__in=["new", "in_progress", "blocked"],
        ).first()
        self.assertIsNotNone(submission)

    def test_send_back_to_form_filling_creates_form_filling_task(self):
        from core.services.task_completion_service import sync_workload_tasks_for_stage

        Task.objects.create(
            application=self.app,
            assigned_staff=self.gargi,
            task_type="form_filling",
            description="Original fill",
            status="completed",
            priority="high",
            deadline=timezone.now(),
            completed_at=timezone.now(),
        )
        review = Task.objects.create(
            application=self.app,
            assigned_staff=self.juhi,
            task_type="form_review",
            description="Review form",
            status="in_progress",
            priority="high",
            deadline=timezone.now() + timedelta(hours=24),
        )
        sync_workload_tasks_for_stage(
            self.app,
            stage_after="in_preparation",
            status_after="under_review",
            kanban_stage="FORM_FILLING",
            actor=self.admin,
        )
        review.refresh_from_db()
        self.assertEqual(review.status, "completed")
        filling = Task.objects.filter(
            application=self.app,
            task_type="form_filling",
            status__in=["new", "in_progress", "blocked"],
        ).first()
        self.assertIsNotNone(filling)

    def test_submitted_creates_delivery_follow_up_task(self):
        from core.services.task_completion_service import sync_workload_tasks_for_stage

        Task.objects.create(
            application=self.app,
            assigned_staff=self.gargi,
            task_type="submission",
            description="Submit",
            status="in_progress",
            priority="high",
            deadline=timezone.now() + timedelta(hours=24),
        )
        sync_workload_tasks_for_stage(
            self.app,
            stage_after="submitted",
            status_after="submitted",
            kanban_stage="SUBMITTED",
            actor=self.gargi,
        )
        submission = Task.objects.get(application=self.app, task_type="submission")
        self.assertEqual(submission.status, "completed")
        follow_up = Task.objects.filter(
            application=self.app,
            task_type="delivery_follow_up",
            status__in=["new", "in_progress", "blocked"],
        ).first()
        self.assertIsNotNone(follow_up)

    def test_line_staff_cannot_complete_step_assigned_to_other(self):
        from core.staff_case_access import staff_can_advance_kanban_stage

        self.app.kanban_stage = "SUBMITTED"
        self.app.save(update_fields=["kanban_stage", "updated_at"])
        Task.objects.create(
            application=self.app,
            assigned_staff=self.gargi,
            task_type="submission",
            description="Submit",
            status="completed",
            priority="high",
            deadline=timezone.now(),
            completed_at=timezone.now(),
        )
        Task.objects.create(
            application=self.app,
            assigned_staff=self.juhi,
            task_type="delivery_follow_up",
            description="Watch result",
            status="new",
            priority="medium",
            deadline=timezone.now() + timedelta(hours=72),
        )
        ok, message = staff_can_advance_kanban_stage(
            self.gargi,
            self.app,
            from_stage="SUBMITTED",
            to_stage="DELIVERED",
        )
        self.assertFalse(ok)
        self.assertIn("juhi", message.lower())

    def test_line_staff_cannot_skip_ahead_before_assignment(self):
        from core.staff_case_access import staff_can_advance_kanban_stage

        self.app.kanban_stage = "SUBMITTED"
        self.app.save(update_fields=["kanban_stage", "updated_at"])
        Task.objects.create(
            application=self.app,
            assigned_staff=self.gargi,
            task_type="submission",
            description="Submit",
            status="completed",
            priority="high",
            deadline=timezone.now(),
            completed_at=timezone.now(),
        )
        # No open delivery task — unassigned/missing is allowed; staff can move.
        ok, message = staff_can_advance_kanban_stage(
            self.gargi,
            self.app,
            from_stage="SUBMITTED",
            to_stage="DELIVERED",
        )
        self.assertTrue(ok)
        self.assertEqual(message, "")


    def test_admin_can_mark_delivered_without_task(self):
        from core.staff_case_access import staff_can_advance_kanban_stage

        self.app.kanban_stage = "SUBMITTED"
        self.app.save(update_fields=["kanban_stage", "updated_at"])
        ok, message = staff_can_advance_kanban_stage(
            self.admin,
            self.app,
            from_stage="SUBMITTED",
            to_stage="DELIVERED",
        )
        self.assertTrue(ok)
        self.assertEqual(message, "")

    def test_line_staff_can_move_to_next_stage_when_assigned(self):
        """Assigned staff may move the case AND update status on their step."""
        from core.staff_case_access import staff_can_advance_kanban_stage

        self.app.kanban_stage = "REVIEW_PENDING"
        self.app.save(update_fields=["kanban_stage", "updated_at"])
        Task.objects.create(
            application=self.app,
            assigned_staff=self.gargi,
            task_type="form_review",
            description="Review form",
            status="new",
            priority="high",
            deadline=timezone.now() + timedelta(hours=24),
        )
        ok, message = staff_can_advance_kanban_stage(
            self.gargi,
            self.app,
            from_stage="REVIEW_PENDING",
            to_stage="READY_FOR_SUBMISSION",
        )
        self.assertTrue(ok)
        self.assertEqual(message, "")

    def test_line_staff_can_update_status_when_assigned_same_stage(self):
        from core.staff_case_access import staff_can_mark_stage_completed

        self.app.kanban_stage = "REVIEW_PENDING"
        self.app.save(update_fields=["kanban_stage", "updated_at"])
        Task.objects.create(
            application=self.app,
            assigned_staff=self.gargi,
            task_type="form_review",
            description="Review form",
            status="new",
            priority="high",
            deadline=timezone.now() + timedelta(hours=24),
        )
        ok, message = staff_can_mark_stage_completed(
            self.gargi,
            self.app,
            stage="REVIEW_PENDING",
        )
        self.assertTrue(ok)
        self.assertEqual(message, "")

    def test_line_staff_can_update_status_when_unassigned(self):
        from core.staff_case_access import staff_can_mark_stage_completed, get_open_task_for_kanban_stage

        self.app.kanban_stage = "REVIEW_PENDING"
        self.app.save(update_fields=["kanban_stage", "updated_at"])
        task = Task.objects.create(
            application=self.app,
            assigned_staff=self.gargi,
            task_type="form_review",
            description="Review form",
            status="new",
            priority="high",
            deadline=timezone.now() + timedelta(hours=24),
        )
        # Clear assignee after create (post_save auto-assign would otherwise fill it).
        Task.objects.filter(pk=task.pk).update(assigned_staff=None)
        open_task = get_open_task_for_kanban_stage(self.app.id, "REVIEW_PENDING")
        self.assertIsNotNone(open_task)
        self.assertIsNone(open_task.assigned_staff_id)
        ok, message = staff_can_mark_stage_completed(
            self.gargi,
            self.app,
            stage="REVIEW_PENDING",
        )
        self.assertTrue(ok, msg=message)
        self.assertEqual(message, "")

    def test_line_staff_can_act_when_no_open_task(self):
        from core.staff_case_access import staff_can_advance_kanban_stage, staff_can_mark_stage_completed

        self.app.kanban_stage = "ASSESSMENT_PENDING"
        self.app.save(update_fields=["kanban_stage", "updated_at"])
        ok_mark, msg_mark = staff_can_mark_stage_completed(
            self.gargi,
            self.app,
            stage="ASSESSMENT_PENDING",
        )
        ok_move, msg_move = staff_can_advance_kanban_stage(
            self.gargi,
            self.app,
            from_stage="ASSESSMENT_PENDING",
            to_stage="ASSESSMENT_COMPLETED",
        )
        self.assertTrue(ok_mark)
        self.assertEqual(msg_mark, "")
        self.assertTrue(ok_move)
        self.assertEqual(msg_move, "")

    def test_line_staff_cannot_update_status_assigned_to_other(self):
        from core.staff_case_access import staff_can_mark_stage_completed

        self.app.kanban_stage = "FORM_FILLING"
        self.app.save(update_fields=["kanban_stage", "updated_at"])
        Task.objects.create(
            application=self.app,
            assigned_staff=self.juhi,
            task_type="form_filling",
            description="Fill form",
            status="new",
            priority="high",
            deadline=timezone.now() + timedelta(hours=24),
        )
        ok, message = staff_can_mark_stage_completed(
            self.gargi,
            self.app,
            stage="FORM_FILLING",
        )
        self.assertFalse(ok)
        self.assertIn("juhi", message.lower())

    def test_line_staff_may_move_to_assessment_completed_when_assigned(self):
        from core.staff_case_access import staff_can_advance_kanban_stage

        self.app.kanban_stage = "ASSESSMENT_PENDING"
        self.app.save(update_fields=["kanban_stage", "updated_at"])
        Task.objects.create(
            application=self.app,
            assigned_staff=self.gargi,
            task_type="document_review",
            description="Assess docs",
            status="new",
            priority="high",
            deadline=timezone.now() + timedelta(hours=24),
        )
        ok, message = staff_can_advance_kanban_stage(
            self.gargi,
            self.app,
            from_stage="ASSESSMENT_PENDING",
            to_stage="ASSESSMENT_COMPLETED",
        )
        self.assertTrue(ok)
        self.assertEqual(message, "")

    def test_ops_manager_can_still_move_to_next_stage(self):
        from core.staff_case_access import staff_can_advance_kanban_stage

        self.app.kanban_stage = "REVIEW_PENDING"
        self.app.save(update_fields=["kanban_stage", "updated_at"])
        ok, message = staff_can_advance_kanban_stage(
            self.juhi,
            self.app,
            from_stage="REVIEW_PENDING",
            to_stage="READY_FOR_SUBMISSION",
        )
        self.assertTrue(ok)
        self.assertEqual(message, "")

    def test_express_plan_overlay_and_all_cases_badge(self):
        from core.evisa import plan_code_is_express
        from core.views import _apply_audit_snapshot
        from core.serializers import TaskListSerializer

        self.app.fee_plan_code = "standard__express"
        self.app.save(update_fields=["fee_plan_code", "updated_at"])
        self.assertTrue(plan_code_is_express(self.app.fee_plan_code))

        snapshot_app = _apply_audit_snapshot(self.app)
        self.assertTrue(plan_code_is_express(snapshot_app.fee_plan_code))
        self.assertIn("express", snapshot_app.fee_plan_code.lower())

        task = Task.objects.create(
            application=self.app,
            assigned_staff=self.gargi,
            task_type="document_review",
            status="new",
            priority="urgent",
        )
        data = TaskListSerializer(task).data
        self.assertTrue(data.get("is_express"))
        self.assertEqual(data.get("fee_plan_code"), "standard__express")
