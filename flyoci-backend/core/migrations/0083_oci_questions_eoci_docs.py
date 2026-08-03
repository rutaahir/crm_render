# Update OCI smart questions / conditional docs: age bands, Portugal, birth UK, marriage outside India, e-OCI docs.

from django.db import migrations
from django.db.models import Q


QUESTION_SERVICE_TYPES = ("new_oci", "oci_renewal", "oci_update", "passport_renewal", "document_audit")
E_OCI_TYPES = ("e_oci", "e-oci")


def _services(apps, service_types):
    Service = apps.get_model("core", "Service")
    return list(Service.objects.filter(service_type__in=service_types, is_active=True))


def forwards(apps, schema_editor):
    ServiceQuestion = apps.get_model("core", "ServiceQuestion")
    DocumentRequirement = apps.get_model("core", "DocumentRequirement")

    for service in _services(apps, QUESTION_SERVICE_TYPES):
        # Nationality: add Portugal
        nationality = ServiceQuestion.objects.filter(service=service, code="nationality").first()
        if nationality:
            options = list(nationality.options or [])
            if "Portugal" not in options:
                # Insert before Other when present
                if "Other" in options:
                    idx = options.index("Other")
                    options.insert(idx, "Portugal")
                else:
                    options.append("Portugal")
                nationality.options = options
                nationality.save(update_fields=["options"])

        # Age bands
        age = ServiceQuestion.objects.filter(service=service, code="ageGroup").first()
        if age:
            age.options = ["Child (under 20)", "Adult (20-60)", "Senior (60+) — renewal not mandatory"]
            age.save(update_fields=["options"])

        # Birth outside UK wording
        birth = ServiceQuestion.objects.filter(service=service, code="birthOutsideCore").first()
        if birth:
            birth.label = "Birth outside United Kingdom?"
            birth.save(update_fields=["label"])

        # Marriage outside India question
        if not ServiceQuestion.objects.filter(service=service, code="marriageOutsideIndia").exists():
            marital = ServiceQuestion.objects.filter(service=service, code="maritalStatus").first()
            display_order = (marital.display_order + 1) if marital else 50
            ServiceQuestion.objects.create(
                service=service,
                code="marriageOutsideIndia",
                label="Marriage outside India?",
                question_type="yes_no",
                options=["Yes", "No"],
                is_required=True,
                display_order=display_order,
                depends_on_code="maritalStatus",
                options_by_answer={"Married": ["Yes", "No"]},
                is_active=True,
            )

        # Retarget child conditions from under 18 → under 20
        DocumentRequirement.objects.filter(
            service=service,
            show_when_question_code="ageGroup",
            show_when_value="Child (under 18)",
        ).update(show_when_value="Child (under 20)")

        # Birth apostille labeling
        DocumentRequirement.objects.filter(service=service, code="birth-proof").update(
            name="Birth Certificate Apostille",
            description=(
                "Apostilled birth certificate required when birth is outside the United Kingdom. "
                "Accepted formats: PDF/JPG/PNG. Max size: 5MB."
            ),
            sample="Upload the full apostilled birth certificate.",
            mistakes="Missing apostille stamp/seal, or mismatch in names/dates.",
        )

        # Marriage outside India docs
        if not DocumentRequirement.objects.filter(service=service, code="marriage-outside-india").exists():
            max_order = (
                DocumentRequirement.objects.filter(service=service)
                .order_by("-display_order")
                .values_list("display_order", flat=True)
                .first()
            ) or 0
            DocumentRequirement.objects.create(
                service=service,
                code="marriage-outside-india",
                name="Marriage Certificate (outside India)",
                description=(
                    "Marriage certificate for marriage outside India. Apostille may be required. "
                    "Accepted formats: PDF/JPG/PNG. Max size: 5MB."
                ),
                mistakes="Missing apostille or unclear names/dates.",
                sample="Upload the full marriage certificate (with apostille if applicable).",
                is_mandatory=True,
                display_order=max_order + 1,
                is_active=True,
                show_when_question_code="marriageOutsideIndia",
                show_when_value="Yes",
            )

        # Portugal residence proof for passport renewal
        if service.service_type == "passport_renewal":
            if not DocumentRequirement.objects.filter(service=service, code="portugal-residence-proof").exists():
                max_order = (
                    DocumentRequirement.objects.filter(service=service)
                    .order_by("-display_order")
                    .values_list("display_order", flat=True)
                    .first()
                ) or 0
                DocumentRequirement.objects.create(
                    service=service,
                    code="portugal-residence-proof",
                    name="Portugal residence / ID proof",
                    description=(
                        "Why needed: residence evidence for Portuguese nationals. "
                        "Accepted formats: PDF/JPG/PNG. Max size: 5MB."
                    ),
                    mistakes="Expired or unclear ID.",
                    sample="Upload clear residence card or national ID.",
                    is_mandatory=True,
                    display_order=max_order + 1,
                    is_active=True,
                    show_when_question_code="nationality",
                    show_when_value="Portugal",
                )

    # e-OCI: Passport, Photo (with size), Address Proof
    for service in _services(apps, E_OCI_TYPES):
        defaults = [
            (
                "passport",
                "Passport Bio Page",
                "Clear scan of the current passport photo page.",
                "Cut-off edges, glare, or unreadable details.",
                "Use a clear full-page scan.",
                1,
            ),
            (
                "photo",
                "Recent Photo (35mm x 45mm)",
                "A clear compliant photo. Size: 35mm x 45mm, plain light background. Accepted formats: JPG/PNG. Max size: 5MB.",
                "Poor background, wrong size, or crop.",
                "Use a plain light background. Photo size 35mm x 45mm.",
                2,
            ),
            (
                "address",
                "Address Proof",
                "Proof of current residence (utility bill, bank statement, or council tax).",
                "Old address or unreadable scan.",
                "Use a recent proof.",
                3,
            ),
        ]
        for code, name, description, mistakes, sample, order in defaults:
            DocumentRequirement.objects.update_or_create(
                service=service,
                code=code,
                defaults={
                    "name": name,
                    "description": description,
                    "mistakes": mistakes,
                    "sample": sample,
                    "is_mandatory": True,
                    "display_order": order,
                    "is_active": True,
                    "show_when_question_code": "",
                    "show_when_value": "",
                },
            )


def backwards(apps, schema_editor):
    ServiceQuestion = apps.get_model("core", "ServiceQuestion")
    DocumentRequirement = apps.get_model("core", "DocumentRequirement")

    for service in _services(apps, QUESTION_SERVICE_TYPES):
        age = ServiceQuestion.objects.filter(service=service, code="ageGroup").first()
        if age:
            age.options = ["Child (under 18)", "Adult (18-60)", "Senior (60+)"]
            age.save(update_fields=["options"])

        ServiceQuestion.objects.filter(service=service, code="marriageOutsideIndia").delete()
        DocumentRequirement.objects.filter(service=service, code="marriage-outside-india").delete()
        DocumentRequirement.objects.filter(service=service, code="portugal-residence-proof").delete()
        DocumentRequirement.objects.filter(
            service=service,
            show_when_question_code="ageGroup",
            show_when_value="Child (under 20)",
        ).update(show_when_value="Child (under 18)")

    for service in _services(apps, E_OCI_TYPES):
        DocumentRequirement.objects.filter(service=service, code__in=["passport", "photo", "address"]).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0082_alter_task_status"),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
