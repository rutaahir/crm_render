from decimal import Decimal

from django.db import migrations, models


def backfill_service_category_and_audit_fee(apps, schema_editor):
    Service = apps.get_model("core", "Service")

    def category_for(service_type: str) -> str:
        key = (service_type or "").strip().lower()
        if key == "document_audit":
            return "audit"
        if key == "apostille":
            return "apostille"
        if key == "passport_renewal":
            return "passport"
        if key.startswith("evisa"):
            return "evisa"
        if "oci" in key:
            return "oci"
        return "other"

    for row in Service.objects.all().iterator():
        updates = []
        desired = category_for(row.service_type)
        if getattr(row, "category", None) != desired:
            row.category = desired
            updates.append("category")
        if row.audit_fee is None:
            row.audit_fee = Decimal("15.00")
            updates.append("audit_fee")
        if updates:
            row.save(update_fields=updates)


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0051_rename_easyfly_sta_entry_d_8f0c2a_idx_easyfly_sta_entry_d_10456b_idx_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="service",
            name="audit_fee",
            field=models.DecimalField(
                decimal_places=2,
                default=15.0,
                help_text="Document-audit fee (for audit service) or audit credit amount applied to this service.",
                max_digits=10,
            ),
        ),
        migrations.AddField(
            model_name="service",
            name="category",
            field=models.CharField(
                choices=[
                    ("oci", "OCI"),
                    ("evisa", "e-Visa"),
                    ("passport", "Passport"),
                    ("apostille", "Apostille"),
                    ("audit", "Document Audit"),
                    ("other", "Other"),
                ],
                db_index=True,
                default="other",
                max_length=32,
            ),
        ),
        migrations.RunPython(backfill_service_category_and_audit_fee, migrations.RunPython.noop),
    ]
