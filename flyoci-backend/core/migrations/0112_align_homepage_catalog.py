"""Align catalog names and rows with the public homepage service cards.

Categories:
  OCI, Indian Passport, Indian Visa, Apostille, Others

Adds OCI renewal for child, renames adult/child passport labels to match
flyoci.com, assigns PAN to Others, and hides extras not shown on the homepage.
"""

from decimal import Decimal

from django.db import migrations


CATEGORY_SEED = [
    ("oci", "OCI", 10),
    ("passport", "Indian Passport", 20),
    ("evisa", "Indian Visa", 30),
    ("apostille", "Apostille", 40),
    ("other", "Others", 50),
]

# (service_type, service_name, category_slug, base_fee, audit_fee, description)
HOMEPAGE_CATALOG = [
    (
        "document_audit",
        "Assessment",
        "oci",
        Decimal("15.00"),
        Decimal("15.00"),
        "Document assessment / early pre-check for OCI applications.",
    ),
    ("new_oci", "New OCI", "oci", Decimal("88.00"), Decimal("15.00"), ""),
    (
        "oci_renewal",
        "OCI Renewal for adult",
        "oci",
        Decimal("78.00"),
        Decimal("15.00"),
        "OCI renewal for adult applicants.",
    ),
    (
        "oci_renewal",
        "OCI Renewal for child (Age under 20)",
        "oci",
        Decimal("78.00"),
        Decimal("15.00"),
        "OCI renewal for children under 20.",
    ),
    ("e_oci", "e-OCI", "oci", Decimal("75.00"), Decimal("15.00"), ""),
    ("oci_link_passport", "OCI link current passport", "oci", Decimal("65.00"), Decimal("15.00"), ""),
    ("oci_through_spouse", "OCI through spouse", "oci", Decimal("95.00"), Decimal("15.00"), ""),
    ("oci_surrender_bundle", "Surrender and OCI bundle", "oci", Decimal("149.00"), Decimal("15.00"), ""),
    (
        "birth_reg_minor_passport",
        "Birth registration and minor passport",
        "passport",
        Decimal("79.00"),
        Decimal("0.00"),
        "",
    ),
    (
        "passport_renewal",
        "Passport renewal for child (age under 18)",
        "passport",
        Decimal("69.00"),
        Decimal("0.00"),
        "Passport renewal support for children under 18.",
    ),
    ("police_clearance", "Police clearance certificate", "passport", Decimal("49.00"), Decimal("0.00"), ""),
    ("surrender_indian_passport", "Surrender of Indian passport", "passport", Decimal("59.00"), Decimal("0.00"), ""),
    ("evisa_1year", "1 year e-Visa", "evisa", Decimal("88.00"), Decimal("0.00"), ""),
    ("evisa_5year", "5 year e-Visa", "evisa", Decimal("120.00"), Decimal("0.00"), ""),
    ("evisa_30days", "30 days e-Visa", "evisa", Decimal("49.00"), Decimal("0.00"), ""),
    ("evisa_business", "Business e-Visa", "evisa", Decimal("99.00"), Decimal("0.00"), ""),
    ("evisa_medical", "Medical e-Visa", "evisa", Decimal("89.00"), Decimal("0.00"), ""),
    ("apostille_birth", "Birth certificate", "apostille", Decimal("45.00"), Decimal("0.00"), ""),
    ("apostille_death", "Death certificate", "apostille", Decimal("45.00"), Decimal("0.00"), ""),
    ("apostille_marriage", "Marriage certificate", "apostille", Decimal("45.00"), Decimal("0.00"), ""),
    ("morocco_turkey_evisa", "Morocco or Turkey e-Visa", "other", Decimal("55.00"), Decimal("0.00"), ""),
    ("pan_card", "PAN CARD SERVICE", "other", Decimal("39.00"), Decimal("0.00"), ""),
    ("uk_passport_renewal", "UK passport renewal", "other", Decimal("89.00"), Decimal("0.00"), ""),
]

HIDE_TYPES = {"passport_services", "express_file", "apostille", "oci_update"}
KEEP_NAMES = {row[1] for row in HOMEPAGE_CATALOG}


def _ensure_standard_plan(FeePlan, service, fee: Decimal) -> None:
    plan = (
        FeePlan.objects.filter(service=service, plan_code="standard").order_by("id").first()
        or FeePlan.objects.filter(service=service, is_default=True).order_by("id").first()
    )
    if plan:
        plan.plan_code = "standard"
        plan.label = plan.label or "Standard"
        plan.fee = fee
        plan.is_default = True
        plan.is_active = True
        plan.save(update_fields=["plan_code", "label", "fee", "is_default", "is_active", "updated_at"])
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


def _find_existing(Service, service_type: str, name: str):
    exact = Service.objects.filter(service_name__iexact=name).order_by("id").first()
    if exact:
        return exact
    if service_type == "oci_renewal" and name.lower().startswith("oci renewal for adult"):
        return (
            Service.objects.filter(service_type="oci_renewal")
            .exclude(service_name__icontains="child")
            .order_by("id")
            .first()
        )
    if service_type == "oci_renewal" and "child" in name.lower():
        return (
            Service.objects.filter(service_type="oci_renewal", service_name__icontains="child")
            .order_by("id")
            .first()
        )
    if service_type == "passport_renewal":
        return Service.objects.filter(service_type="passport_renewal").order_by("id").first()
    matches = list(Service.objects.filter(service_type=service_type).order_by("id"))
    if len(matches) == 1:
        return matches[0]
    return None


def forwards(apps, schema_editor):
    Category = apps.get_model("core", "Category")
    Service = apps.get_model("core", "Service")
    FeePlan = apps.get_model("core", "FeePlan")

    categories = {}
    for slug, name, order in CATEGORY_SEED:
        row, _ = Category.objects.get_or_create(
            slug=slug,
            defaults={"name": name, "display_order": order, "is_active": True},
        )
        updates = []
        if row.name != name:
            row.name = name
            updates.append("name")
        if row.display_order != order:
            row.display_order = order
            updates.append("display_order")
        if not row.is_active:
            row.is_active = True
            updates.append("is_active")
        if updates:
            updates.append("updated_at")
            row.save(update_fields=updates)
        categories[slug] = row

    for service_type, name, category_slug, fee, audit_fee, description in HOMEPAGE_CATALOG:
        category = categories[category_slug]
        row = _find_existing(Service, service_type, name)
        if row is None:
            row = Service.objects.create(
                service_name=name,
                description=description,
                base_fee=fee,
                government_fee=Decimal("0.00"),
                total_fee=fee,
                audit_fee=audit_fee,
                service_type=service_type,
                category=category,
                is_active=True,
            )
        else:
            row.service_name = name
            row.service_type = service_type
            row.category = category
            row.description = description or row.description
            row.base_fee = fee
            row.total_fee = fee
            row.government_fee = Decimal("0.00")
            row.audit_fee = audit_fee
            row.is_active = True
            row.save(
                update_fields=[
                    "service_name",
                    "service_type",
                    "category",
                    "description",
                    "base_fee",
                    "total_fee",
                    "government_fee",
                    "audit_fee",
                    "is_active",
                    "updated_at",
                ]
            )
        _ensure_standard_plan(FeePlan, row, fee)

    Service.objects.filter(service_type__in=HIDE_TYPES).exclude(service_name__in=KEEP_NAMES).update(
        is_active=False
    )


def backwards(apps, schema_editor):
    Service = apps.get_model("core", "Service")
    Service.objects.filter(service_name="OCI Renewal for adult").update(service_name="OCI Renewal")
    Service.objects.filter(service_name="Passport renewal for child (age under 18)").update(
        service_name="Passport renewal"
    )
    Service.objects.filter(service_name="OCI Renewal for child (Age under 20)").update(is_active=False)


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0111_backfill_document_question_gates"),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
