from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db import transaction

from core.models import Application, StaffUser
from core.services.submission_task_service import ensure_submission_task
from core.views import ApplicationListCreateAPIView


class Command(BaseCommand):
	help = "Create missing submission tasks for cases already in READY_FOR_SUBMISSION."

	def add_arguments(self, parser):
		parser.add_argument(
			"--dry-run",
			action="store_true",
			help="Only print what would be created (no DB writes).",
		)

	@transaction.atomic
	def handle(self, *args, **options):
		dry_run = bool(options.get("dry_run"))
		admin_actor = StaffUser.objects.filter(is_active=True, role="admin").order_by("id").first()

		qs = (
			Application.objects.select_related("service", "user")
			.filter(kanban_stage="READY_FOR_SUBMISSION")
			.order_by("id")
		)
		count = qs.count()
		self.stdout.write(self.style.SUCCESS(f"Found {count} READY_FOR_SUBMISSION case(s)."))
		if count == 0:
			return

		created_or_existing = 0
		for app in qs.iterator():
			# Safety: if kanban_stage isn't persisted but resolves to READY_FOR_SUBMISSION, include it.
			resolved = ApplicationListCreateAPIView.resolve_kanban_stage_for_app(app)
			if resolved != "READY_FOR_SUBMISSION":
				continue

			if dry_run:
				self.stdout.write(f"[dry-run] ensure submission task for {app.reference_number} (id={app.id})")
				continue

			task = ensure_submission_task(app.id, approved_by=admin_actor)
			if task:
				created_or_existing += 1

		if dry_run:
			self.stdout.write(self.style.WARNING("Dry run complete (no tasks created)."))
		else:
			self.stdout.write(self.style.SUCCESS(f"Backfill complete. Ensured tasks for {created_or_existing} case(s)."))

