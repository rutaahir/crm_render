from django.core.management.base import BaseCommand
from django.utils import timezone

from core.accuracy import save_daily_accuracy_snapshots


class Command(BaseCommand):
    help = "Calculate and store daily staff accuracy snapshots"

    def add_arguments(self, parser):
        parser.add_argument(
            "--date",
            dest="snapshot_date",
            help="Snapshot date in YYYY-MM-DD format (default: today)",
        )

    def handle(self, *args, **options):
        date_raw = (options.get("snapshot_date") or "").strip()
        if date_raw:
            try:
                snapshot_day = timezone.datetime.fromisoformat(date_raw).date()
            except ValueError as exc:
                raise ValueError("--date must use YYYY-MM-DD format") from exc
        else:
            snapshot_day = timezone.localdate()

        snapshots = save_daily_accuracy_snapshots(snapshot_day=snapshot_day)
        self.stdout.write(
            self.style.SUCCESS(
                f"Saved {len(snapshots)} staff accuracy snapshots for {snapshot_day.isoformat()}"
            )
        )
