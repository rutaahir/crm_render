"""Staff case/task isolation unit tests (no DB migrations required)."""

from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from core.models import StaffUser
from core.staff_case_access import (
	staff_can_access_application,
	staff_can_access_task,
	staff_is_case_manager,
	staff_requires_case_isolation,
)
from core.views import _deny_if_staff_lacks_application_access, _deny_if_staff_lacks_task_access


class StaffCaseAccessHelperTests(SimpleTestCase):
	def test_role_classification(self):
		admin_user = StaffUser(role="admin", username="a", password="x", full_name="A")
		admin_user.id = 1
		ops_user = StaffUser(role="ops_manager", username="o", password="x", full_name="O")
		ops_user.id = 2
		line_user = StaffUser(role="case_processor", username="c", password="x", full_name="C")
		line_user.id = 3

		self.assertTrue(staff_is_case_manager(admin_user))
		self.assertTrue(staff_is_case_manager(ops_user))
		self.assertFalse(staff_is_case_manager(line_user))
		self.assertTrue(staff_requires_case_isolation(line_user))
		self.assertFalse(staff_requires_case_isolation(admin_user))

	@patch("core.staff_case_access.staff_is_primary_assignee", return_value=True)
	def test_task_access_requires_own_assignment_and_case_ownership(self, _mock_primary):
		alice = StaffUser(role="case_processor", username="alice", password="x", full_name="Alice")
		alice.id = 10
		admin = StaffUser(role="admin", username="admin", password="x", full_name="Admin")
		admin.id = 1

		own_task = SimpleNamespace(assigned_staff_id=10, application_id=99, status="in_progress")
		peer_task = SimpleNamespace(assigned_staff_id=20, application_id=99, status="in_progress")
		unassigned = SimpleNamespace(assigned_staff_id=None, application_id=99, status="in_progress")
		completed_own = SimpleNamespace(
			assigned_staff_id=10,
			application_id=99,
			status="completed",
			completed_by_id=10,
		)

		self.assertTrue(staff_can_access_task(alice, own_task))
		self.assertTrue(staff_can_access_task(alice, completed_own))
		self.assertFalse(staff_can_access_task(alice, peer_task))
		self.assertFalse(staff_can_access_task(alice, unassigned))
		self.assertTrue(staff_can_access_task(admin, peer_task))

	@patch("core.staff_case_access.staff_has_closed_task_on_application", return_value=False)
	@patch("core.staff_case_access.staff_is_primary_assignee", return_value=False)
	def test_leftover_task_hidden_when_someone_else_owns_case(self, _mock_primary, _mock_closed):
		"""Spartan has an old open task, but Parita owns the case → Spartan cannot see it."""
		spartan = StaffUser(role="case_processor", username="spartan1", password="x", full_name="Spartan")
		spartan.id = 10
		leftover = SimpleNamespace(assigned_staff_id=10, application_id=75, status="in_progress")
		self.assertFalse(staff_can_access_task(spartan, leftover))
		self.assertFalse(staff_can_access_application(spartan, SimpleNamespace(id=75)))

	@patch("core.staff_case_access.staff_has_closed_task_on_application", return_value=False)
	@patch("core.staff_case_access.staff_is_primary_assignee")
	def test_application_access_uses_primary_owner(self, mock_primary, _mock_closed):
		alice = StaffUser(role="case_processor", username="alice", password="x", full_name="Alice")
		alice.id = 10
		admin = StaffUser(role="admin", username="admin", password="x", full_name="Admin")
		admin.id = 1
		app = SimpleNamespace(id=99)

		mock_primary.return_value = True
		self.assertTrue(staff_can_access_application(alice, app))
		mock_primary.assert_called_with(alice, 99)

		mock_primary.return_value = False
		self.assertFalse(staff_can_access_application(alice, app))
		self.assertTrue(staff_can_access_application(admin, app))


class StaffDenyHelperTests(SimpleTestCase):
	def test_deny_helpers_return_404_for_isolated_staff(self):
		alice = StaffUser(role="case_processor", username="alice", password="x", full_name="Alice")
		alice.id = 10
		peer_task = SimpleNamespace(assigned_staff_id=20, application_id=1)
		app = SimpleNamespace(id=55)

		denied_task = _deny_if_staff_lacks_task_access(alice, peer_task)
		self.assertIsNotNone(denied_task)
		self.assertEqual(denied_task.status_code, 404)

		with patch("core.views.staff_can_access_application", return_value=False):
			denied_app = _deny_if_staff_lacks_application_access(alice, app)
		self.assertIsNotNone(denied_app)
		self.assertEqual(denied_app.status_code, 404)

		admin = StaffUser(role="admin", username="admin", password="x", full_name="Admin")
		admin.id = 1
		self.assertIsNone(_deny_if_staff_lacks_task_access(admin, peer_task))
