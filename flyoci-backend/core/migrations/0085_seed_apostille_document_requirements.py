"""Seed default DocumentRequirement rows for apostille certificate services."""

from django.db import migrations


APOSTILLE_TYPES = ("apostille_marriage", "apostille_birth", "apostille_death")

DOCS_BY_TYPE = {
    "apostille_marriage": "Marriage certificate",
    "apostille_birth": "Birth certificate",
    "apostille_death": "Death certificate",
}


def forwards(apps, schema_editor):
    Service = apps.get_model("core", "Service")
    DocumentRequirement = apps.get_model("core", "DocumentRequirement")

    for service_type in APOSTILLE_TYPES:
        service = Service.objects.filter(service_type=service_type, is_active=True).order_by("id").first()
        if service is None:
            continue
        if DocumentRequirement.objects.filter(service=service).exists():
            continue

        cert = DOCS_BY_TYPE[service_type]
        rows = [
            (
                "document-copy",
                f"{cert} for Apostille",
                f"Upload the full {cert.lower()} that requires apostille/legalization.",
                "Uploading partial pages or unreadable scans.",
                "Use full, clear PDF or high-resolution image.",
                True,
                10,
            ),
            (
                "identity-proof",
                "Applicant ID proof",
                "Passport or national ID of the applicant/requester.",
                "Expired ID or cropped identity page.",
                "Upload the full biodata/ID card image.",
                True,
                20,
            ),
            (
                "address-proof",
                "Current address proof",
                "Recent utility bill, bank statement, or residence document.",
                "Old address proof or mismatched name.",
                "Use a recent proof with visible issue date.",
                True,
                30,
            ),
            (
                "authorization-letter",
                "Authorization letter (if applicable)",
                "Authorization letter when someone applies on behalf of applicant.",
                "Unsigned letter or missing applicant details.",
                "Signed authorization with applicant details.",
                False,
                40,
            ),
        ]
        for code, name, description, mistakes, sample, mandatory, order in rows:
            DocumentRequirement.objects.create(
                service=service,
                code=code,
                name=name,
                description=description,
                mistakes=mistakes,
                sample=sample,
                is_mandatory=mandatory,
                display_order=order,
                is_active=True,
            )


def backwards(apps, schema_editor):
    Service = apps.get_model("core", "Service")
    DocumentRequirement = apps.get_model("core", "DocumentRequirement")
    service_ids = list(
        Service.objects.filter(service_type__in=APOSTILLE_TYPES).values_list("id", flat=True)
    )
    DocumentRequirement.objects.filter(
        service_id__in=service_ids,
        code__in=["document-copy", "identity-proof", "address-proof", "authorization-letter"],
    ).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0084_application_audit_fee_pence_default_zero"),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
