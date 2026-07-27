"""Clear seeded catalog services and hide Document Audit as a category."""

from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db.models import Count, ProtectedError

from core.models import Category, Service


class Command(BaseCommand):
    help = "Delete seed Service rows (when safe) and deactivate the audit category."

    def handle(self, *args, **options):
        deleted = 0
        skipped = 0
        deactivated = 0

        for service in Service.objects.annotate(app_count=Count("applications")).order_by("id"):
            if service.app_count > 0:
                if service.is_active:
                    service.is_active = False
                    service.save(update_fields=["is_active", "updated_at"])
                    deactivated += 1
                skipped += 1
                self.stdout.write(
                    self.style.WARNING(
                        f"Skipped {service.service_type!r} (id={service.id}) — has applications; deactivated."
                    )
                )
                continue
            try:
                name = service.service_name
                sid = service.id
                service.delete()
                deleted += 1
                self.stdout.write(self.style.SUCCESS(f"Deleted service {name!r} (id={sid})."))
            except ProtectedError:
                skipped += 1
                self.stdout.write(self.style.WARNING(f"Protected: could not delete service id={service.id}."))

        audit_cats = Category.objects.filter(slug="audit")
        for cat in audit_cats:
            # Repoint any leftover services off the audit category, then remove/hide it.
            Service.objects.filter(category=cat).update(category=None)
            cat.is_active = False
            cat.name = "Document Audit (hidden)"
            cat.save(update_fields=["is_active", "name", "updated_at"])
            self.stdout.write(self.style.SUCCESS(f"Deactivated category {cat.slug!r} (id={cat.id})."))

        self.stdout.write(
            self.style.NOTICE(
                f"Done. deleted={deleted} skipped={skipped} deactivated_with_apps={deactivated}"
            )
        )
