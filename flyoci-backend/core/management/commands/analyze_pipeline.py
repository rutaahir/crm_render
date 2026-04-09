from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db.models import Count, Q
from django.utils import timezone

from core.models import Application


class Command(BaseCommand):
    help = "Analyze pipeline flow across all services and report stage/status health."

    def add_arguments(self, parser):
        parser.add_argument(
            "--service-type",
            type=str,
            default="",
            help="Filter by service type (e.g. new_oci, oci_renewal, evisa_1year, passport_renewal).",
        )
        parser.add_argument(
            "--sample-limit",
            type=int,
            default=10,
            help="Max rows to print for each grouped section.",
        )

    def handle(self, *args, **options):
        service_type = (options.get("service_type") or "").strip()
        sample_limit = max(int(options.get("sample_limit") or 10), 1)

        qs = Application.objects.select_related("service", "user").all()
        if service_type:
            qs = qs.filter(service__service_type=service_type)

        total = qs.count()
        now = timezone.now()
        stale_cutoff = now - timedelta(hours=48)

        self.stdout.write(self.style.SUCCESS("=== FlyOCI Pipeline Analysis ==="))
        self.stdout.write(f"Scope: {'ALL SERVICES' if not service_type else service_type}")
        self.stdout.write(f"Generated at: {now.isoformat()}")
        self.stdout.write(f"Total applications: {total}")

        if total == 0:
            self.stdout.write(self.style.WARNING("No applications found for this scope."))
            return

        self._print_grouped(
            "Applications by Service Type",
            qs.values("service__service_type").annotate(total=Count("id")).order_by("-total", "service__service_type"),
            ("service__service_type", "total"),
            sample_limit,
        )

        self._print_grouped(
            "Applications by Case Type",
            qs.values("case_type").annotate(total=Count("id")).order_by("-total", "case_type"),
            ("case_type", "total"),
            sample_limit,
        )

        self._print_grouped(
            "Applications by Current Stage",
            qs.values("current_stage").annotate(total=Count("id")).order_by("-total", "current_stage"),
            ("current_stage", "total"),
            sample_limit,
        )

        self._print_grouped(
            "Applications by Application Status",
            qs.values("application_status").annotate(total=Count("id")).order_by("-total", "application_status"),
            ("application_status", "total"),
            sample_limit,
        )

        self._print_grouped(
            "Applications by Audit Result",
            qs.values("audit_result").annotate(total=Count("id")).order_by("-total", "audit_result"),
            ("audit_result", "total"),
            sample_limit,
        )

        self._print_grouped(
            "Applications by Kanban Stage",
            qs.values("kanban_stage").annotate(total=Count("id")).order_by("-total", "kanban_stage"),
            ("kanban_stage", "total"),
            sample_limit,
        )

        self._print_grouped(
            "Payment Health (audit/full)",
            qs.values("audit_payment_status", "full_payment_status").annotate(total=Count("id")).order_by(
                "-total", "audit_payment_status", "full_payment_status"
            ),
            ("audit_payment_status", "full_payment_status", "total"),
            sample_limit,
        )

        correction_open = qs.filter(application_status="correction_requested").count()
        correction_waiting_review = qs.filter(application_status="reuploaded_pending_review").count()
        correction_stale = qs.filter(
            application_status="correction_requested",
            correction_requested_at__isnull=False,
            correction_requested_at__lt=stale_cutoff,
        ).count()
        pending_audit_older_48h = qs.filter(
            application_status="audit_pending",
            updated_at__lt=stale_cutoff,
        ).count()

        self.stdout.write("\n-- Queue Health --")
        self.stdout.write(f"correction_requested: {correction_open}")
        self.stdout.write(f"reuploaded_pending_review: {correction_waiting_review}")
        self.stdout.write(f"correction_requested older than 48h: {correction_stale}")
        self.stdout.write(f"audit_pending older than 48h: {pending_audit_older_48h}")

        # Integrity checks to catch pipeline drift/regressions.
        anomalies = {
            "paid-but-not-paid-status": qs.filter(payment_confirmed=True).exclude(application_status="paid").count(),
            "completed-without-paid": qs.filter(application_status="completed", payment_confirmed=False).count(),
            "green-audit-still-correction": qs.filter(audit_result="green", application_status="correction_requested").count(),
            "correction-status-without-flagged-docs": qs.filter(
                application_status="correction_requested"
            ).filter(Q(flagged_documents=[]) | Q(flagged_documents__isnull=True)).count(),
            "full-payment-paid-while-audit-pending": qs.filter(
                full_payment_status="paid", application_status="audit_pending"
            ).count(),
        }

        self.stdout.write("\n-- Integrity Checks --")
        for key, value in anomalies.items():
            level = self.style.WARNING if value else (lambda x: x)
            self.stdout.write(level(f"{key}: {value}"))

        self.stdout.write(self.style.SUCCESS("\nPipeline analysis complete."))

    def _print_grouped(self, title, queryset, fields, limit):
        self.stdout.write(f"\n-- {title} --")
        rows = list(queryset[:limit])
        if not rows:
            self.stdout.write("(no rows)")
            return

        for row in rows:
            line = " | ".join(f"{field}={row.get(field)!r}" for field in fields)
            self.stdout.write(line)