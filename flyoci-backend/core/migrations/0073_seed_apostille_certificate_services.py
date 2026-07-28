"""Add Apostille certificate services to the catalog.

Marriage / birth / death certificate under the Apostille category.
"""

from decimal import Decimal

from django.db import migrations, models


SERVICE_TYPE_CHOICES = [
    ("new_oci", "New OCI"),
    ("oci_renewal", "OCI Renewal"),
    ("oci_update", "OCI Update (Gratis)"),
    ("oci_link_passport", "OCI link current passport"),
    ("oci_through_spouse", "OCI through spouse"),
    ("e_oci", "e-OCI"),
    ("oci_surrender_bundle", "Surrender and OCI bundle"),
    ("passport_services", "Passport services"),
    ("passport_renewal", "Passport renewal"),
    ("birth_reg_minor_passport", "Birth registration and minor passport"),
    ("surrender_indian_passport", "Surrender of Indian passport"),
    ("police_clearance", "Police clearance certificate"),
    ("evisa_30days", "30 days e-Visa"),
    ("evisa_1year", "1 year e-Visa"),
    ("evisa_5year", "5 year e-Visa"),
    ("evisa_business", "Business e-Visa"),
    ("evisa_medical", "Medical e-Visa"),
    ("apostille", "Apostille Services"),
    ("apostille_marriage", "Marriage certificate"),
    ("apostille_birth", "Birth certificate"),
    ("apostille_death", "Death certificate"),
    ("uk_passport_renewal", "UK passport renewal"),
    ("morocco_turkey_evisa", "Morocco or Turkey e-Visa"),
    ("express_file", "Express file"),
    ("pan_card", "PAN CARD SERVICE"),
    ("document_audit", "Assessment"),
]

APOSTILLE_SERVICES = [
    ("apostille_marriage", "Marriage certificate", Decimal("0.00")),
    ("apostille_birth", "Birth certificate", Decimal("0.00")),
    ("apostille_death", "Death certificate", Decimal("0.00")),
]


def _unique_name(Service, desired: str, exclude_id: int | None = None) -> str:
    name = desired[:255]
    clash = Service.objects.filter(service_name__iexact=name).exclude(id=exclude_id or 0).first()
    if not clash:
        return name
    if not clash.applications.exists():
        clash.service_name = f"archived-{clash.id}-{clash.service_name}"[:255]
        clash.is_active = False
        clash.save(update_fields=["service_name", "is_active", "updated_at"])
        return name
    suffix = 2
    while True:
        candidate = f"{desired[:240]} ({suffix})"
        if not Service.objects.filter(service_name__iexact=candidate).exclude(id=exclude_id or 0).exists():
            return candidate
        suffix += 1


def _ensure_fee_plan(FeePlan, service, fee: Decimal) -> None:
    plan = (
        FeePlan.objects.filter(service=service, plan_code="standard").order_by("id").first()
        or FeePlan.objects.filter(service=service, is_default=True).order_by("id").first()
    )
    if plan:
        plan.fee = fee
        plan.is_default = True
        plan.is_active = True
        plan.save(update_fields=["fee", "is_default", "is_active", "updated_at"])
        return
    FeePlan.objects.create(
        service=service,
        plan_code="standard",
        label="Standard",
        fee=fee,
        is_default=True,
        is_active=True,
        display_order=1,
    )


def forwards(apps, schema_editor):
    Category = apps.get_model("core", "Category")
    Service = apps.get_model("core", "Service")
    FeePlan = apps.get_model("core", "FeePlan")

    apostille, _ = Category.objects.get_or_create(
        slug="apostille",
        defaults={"name": "Apostille", "display_order": 40, "is_active": True},
    )
    if apostille.name != "Apostille" or not apostille.is_active or apostille.display_order != 40:
        apostille.name = "Apostille"
        apostille.is_active = True
        apostille.display_order = 40
        apostille.save(update_fields=["name", "is_active", "display_order", "updated_at"])

    for service_type, name, fee in APOSTILLE_SERVICES:
        row = Service.objects.filter(service_type=service_type).order_by("id").first()
        if row is None:
            row = Service.objects.filter(service_name__iexact=name).order_by("id").first()
        if row is None:
            row = Service.objects.create(
                service_name=_unique_name(Service, name),
                description="",
                base_fee=fee,
                government_fee=Decimal("0.00"),
                total_fee=fee,
                audit_fee=Decimal("0.00"),
                service_type=service_type,
                category=apostille,
                is_active=True,
            )
        else:
            row.service_name = _unique_name(Service, name, exclude_id=row.id)
            row.service_type = service_type
            row.category = apostille
            row.base_fee = fee
            row.total_fee = fee
            row.government_fee = Decimal("0.00")
            row.is_active = True
            row.save(
                update_fields=[
                    "service_name",
                    "service_type",
                    "category",
                    "base_fee",
                    "total_fee",
                    "government_fee",
                    "is_active",
                    "updated_at",
                ]
            )
        _ensure_fee_plan(FeePlan, row, fee)


def backwards(apps, schema_editor):
    Service = apps.get_model("core", "Service")
    Service.objects.filter(
        service_type__in=["apostille_marriage", "apostille_birth", "apostille_death"]
    ).update(is_active=False)


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0072_replace_service_catalog"),
    ]

    operations = [
        migrations.AlterField(
            model_name="service",
            name="service_type",
            field=models.CharField(choices=SERVICE_TYPE_CHOICES, max_length=50),
        ),
        migrations.RunPython(forwards, backwards),
    ]
