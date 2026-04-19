# // FLYOCI-FIX: BUG-4

import logging

from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q

from core.models import Application

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Fix known application state mismatches and report manual-review records."

    @transaction.atomic
    def handle(self, *args, **options):
        fixed_type_a = 0
        fixed_type_b = 0
        flagged_type_c = 0

        # Type A: payment indicates paid but status was not updated.
        type_a_qs = Application.objects.filter(
            Q(payment_confirmed=True)
            | Q(full_payment_status="paid")
            | Q(full_payment_paid_at__isnull=False)
            | Q(full_payment_id__isnull=False)
        ).exclude(application_status="PAYMENT_CONFIRMED")

        for app in type_a_qs.iterator():
            app.application_status = "PAYMENT_CONFIRMED"
            app.save(update_fields=["application_status", "updated_at"])
            fixed_type_a += 1

        # Type B: correction_requested but flagged_documents missing.
        type_b_qs = Application.objects.filter(application_status="correction_requested").filter(
            Q(flagged_documents__isnull=True) | Q(flagged_documents=[])
        )

        for app in type_b_qs.iterator():
            app.flagged_documents = []
            app.application_status = "audit_pending"
            app.current_stage = "audit_pending"
            app.save(update_fields=["flagged_documents", "application_status", "current_stage", "updated_at"])
            fixed_type_b += 1
            logger.warning(
                "Type B mismatch fixed for application id=%s reference=%s",
                app.id,
                app.reference_number,
            )

        # Type C: full-payment marked paid but audit still pending. Manual review only.
        type_c_qs = Application.objects.filter(
            Q(full_payment_status="paid")
            | Q(full_payment_paid_at__isnull=False)
            | Q(full_payment_id__isnull=False)
        ).filter(audit_result="pending")

        for app in type_c_qs.iterator():
            flagged_type_c += 1
            logger.warning(
                "Type C manual review required: application id=%s reference=%s",
                app.id,
                app.reference_number,
            )

        self.stdout.write(self.style.SUCCESS("State mismatch fix completed."))
        self.stdout.write(f"Type A fixed: {fixed_type_a}")
        self.stdout.write(f"Type B fixed: {fixed_type_b}")
        self.stdout.write(f"Type C flagged for manual review: {flagged_type_c}")
