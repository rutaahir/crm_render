"""Copy passport renewal document checklist onto Passport Services (and UK passport)."""

from django.db import migrations

SOURCE_TYPE = "passport_renewal"
TARGET_TYPES = ("passport_services", "uk_passport_renewal")


def forwards(apps, schema_editor):
    Service = apps.get_model("core", "Service")
    DocumentRequirement = apps.get_model("core", "DocumentRequirement")

    source = Service.objects.filter(service_type=SOURCE_TYPE).order_by("id").first()
    if source is None:
        return

    source_rows = list(
        DocumentRequirement.objects.filter(service=source, is_active=True).order_by("display_order", "id")
    )
    if not source_rows:
        return

    for service_type in TARGET_TYPES:
        target = Service.objects.filter(service_type=service_type).order_by("id").first()
        if target is None:
            continue
        if DocumentRequirement.objects.filter(service=target).exists():
            continue
        for row in source_rows:
            DocumentRequirement.objects.create(
                service=target,
                code=row.code,
                name=row.name,
                description=row.description,
                mistakes=row.mistakes,
                sample=row.sample,
                is_mandatory=row.is_mandatory,
                display_order=row.display_order,
                is_active=row.is_active,
                allowed_file_types=list(row.allowed_file_types or []),
                max_file_size_mb=row.max_file_size_mb,
                show_when_question_code=getattr(row, "show_when_question_code", "") or "",
                show_when_value=getattr(row, "show_when_value", "") or "",
            )


def backwards(apps, schema_editor):
    Service = apps.get_model("core", "Service")
    DocumentRequirement = apps.get_model("core", "DocumentRequirement")
    source = Service.objects.filter(service_type=SOURCE_TYPE).order_by("id").first()
    source_codes = set()
    if source is not None:
        source_codes = set(
            DocumentRequirement.objects.filter(service=source).values_list("code", flat=True)
        )
    if not source_codes:
        return
    target_ids = list(Service.objects.filter(service_type__in=TARGET_TYPES).values_list("id", flat=True))
    DocumentRequirement.objects.filter(service_id__in=target_ids, code__in=source_codes).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0103_task_completed_by"),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
