"""Replace catalog services with the standard FlyOCI product list.

Removes (deletes when unused / deactivates when linked to applications) prior
catalog rows, then upserts:

OCI → OCI link current passport, OCI through spouse, e-OCI,
      Surrender and OCI bundle, New OCI, OCI Renewal
Indian Passport → Passport services, Passport renewal,
      Birth registration and minor passport, Surrender of Indian passport,
      Police clearance certificate
Indian Visa → 30 days / 1 year / 5 year / Business / Medical e-Visa
Others → UK passport renewal, Morocco or Turkey e-Visa, Express file
(no category) → PAN CARD SERVICE
"""

from decimal import Decimal

from django.db import migrations, models
from django.db.models import Count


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
    ("uk_passport_renewal", "UK passport renewal"),
    ("morocco_turkey_evisa", "Morocco or Turkey e-Visa"),
    ("express_file", "Express file"),
    ("pan_card", "PAN CARD SERVICE"),
    ("apostille", "Apostille Services"),
    ("document_audit", "Assessment"),
]

# (service_type, display_name, category_slug|None, default_fee)
CATALOG = [
    ("oci_link_passport", "OCI link current passport", "oci", Decimal("0.00")),
    ("oci_through_spouse", "OCI through spouse", "oci", Decimal("0.00")),
    ("e_oci", "e-OCI", "oci", Decimal("0.00")),
    ("oci_surrender_bundle", "Surrender and OCI bundle", "oci", Decimal("0.00")),
    ("new_oci", "New OCI", "oci", Decimal("88.00")),
    ("oci_renewal", "OCI Renewal", "oci", Decimal("78.00")),
    ("passport_services", "Passport services", "passport", Decimal("0.00")),
    ("passport_renewal", "Passport renewal", "passport", Decimal("0.00")),
    ("birth_reg_minor_passport", "Birth registration and minor passport", "passport", Decimal("0.00")),
    ("surrender_indian_passport", "Surrender of Indian passport", "passport", Decimal("0.00")),
    ("police_clearance", "Police clearance certificate", "passport", Decimal("0.00")),
    ("evisa_30days", "30 days e-Visa", "evisa", Decimal("0.00")),
    ("evisa_1year", "1 year e-Visa", "evisa", Decimal("88.00")),
    ("evisa_5year", "5 year e-Visa", "evisa", Decimal("80.00")),
    ("evisa_business", "Business e-Visa", "evisa", Decimal("0.00")),
    ("evisa_medical", "Medical e-Visa", "evisa", Decimal("0.00")),
    ("uk_passport_renewal", "UK passport renewal", "other", Decimal("0.00")),
    ("morocco_turkey_evisa", "Morocco or Turkey e-Visa", "other", Decimal("0.00")),
    ("express_file", "Express file", "other", Decimal("0.00")),
    ("pan_card", "PAN CARD SERVICE", None, Decimal("0.00")),
]

KEEP_TYPES = {row[0] for row in CATALOG}


def _unique_name(Service, desired: str, exclude_id: int | None = None) -> str:
    name = desired[:255]
    if not Service.objects.filter(service_name__iexact=name).exclude(id=exclude_id or 0).exists():
        return name
    # Prefer exact target name — free it from inactive duplicates when possible.
    clash = Service.objects.filter(service_name__iexact=name).exclude(id=exclude_id or 0).first()
    if clash and not clash.applications.exists():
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
        plan.label = plan.label or "Standard"
        plan.fee = fee
        plan.is_default = True
        plan.is_active = True
        plan.save(update_fields=["label", "fee", "is_default", "is_active", "updated_at"])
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

    categories = {row.slug: row for row in Category.objects.all()}
    for slug, name, order in (
        ("oci", "OCI", 10),
        ("passport", "Indian Passport", 20),
        ("evisa", "Indian Visa", 30),
        ("other", "Others", 50),
    ):
        row = categories.get(slug)
        if row is None:
            row = Category.objects.create(
                slug=slug,
                name=name,
                display_order=order,
                is_active=True,
            )
        else:
            row.name = name
            row.display_order = order
            row.is_active = True
            row.save(update_fields=["name", "display_order", "is_active", "updated_at"])
        categories[slug] = row

    kept_ids: set[int] = set()

    for service_type, name, category_slug, fee in CATALOG:
        category = categories.get(category_slug) if category_slug else None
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
                category=category,
                is_active=True,
            )
        else:
            row.service_name = _unique_name(Service, name, exclude_id=row.id)
            row.service_type = service_type
            row.category = category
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
        kept_ids.add(row.id)

        # Collapse duplicate service_type rows onto the canonical one.
        for dup in Service.objects.filter(service_type=service_type).exclude(id=row.id):
            if dup.applications.exists():
                dup.is_active = False
                dup.save(update_fields=["is_active", "updated_at"])
            else:
                dup.delete()

    # Remove leftover catalog rows that are not part of the new list.
    leftovers = (
        Service.objects.exclude(id__in=kept_ids)
        .annotate(app_count=Count("applications"))
        .order_by("id")
    )
    for svc in leftovers:
        if svc.app_count > 0:
            svc.is_active = False
            svc.save(update_fields=["is_active", "updated_at"])
        else:
            svc.delete()


def backwards(apps, schema_editor):
    # Irreversible catalog replace — leave rows in place.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0071_seed_standard_service_categories"),
    ]

    operations = [
        migrations.AlterField(
            model_name="service",
            name="service_type",
            field=models.CharField(choices=SERVICE_TYPE_CHOICES, max_length=50),
        ),
        migrations.RunPython(forwards, backwards),
    ]
