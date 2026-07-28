"""Set catalog service prices and keep Assessment under OCI.

- Fills standard fees for every active catalog service
- Sets £15 assessment (audit_fee) on OCI services
- Ensures active document_audit product under the OCI category (£15)
"""

from decimal import Decimal

from django.db import migrations


# service_type -> (service_fee, assessment_fee)
SERVICE_PRICING = {
    # OCI (+ assessment)
    "new_oci": (Decimal("88.00"), Decimal("15.00")),
    "oci_renewal": (Decimal("78.00"), Decimal("15.00")),
    "oci_link_passport": (Decimal("65.00"), Decimal("15.00")),
    "oci_through_spouse": (Decimal("95.00"), Decimal("15.00")),
    "e_oci": (Decimal("75.00"), Decimal("15.00")),
    "oci_surrender_bundle": (Decimal("149.00"), Decimal("15.00")),
    "oci_update": (Decimal("50.00"), Decimal("15.00")),
    # Indian Passport
    "passport_services": (Decimal("55.00"), Decimal("0.00")),
    "passport_renewal": (Decimal("69.00"), Decimal("0.00")),
    "birth_reg_minor_passport": (Decimal("79.00"), Decimal("0.00")),
    "surrender_indian_passport": (Decimal("59.00"), Decimal("0.00")),
    "police_clearance": (Decimal("49.00"), Decimal("0.00")),
    # Indian Visa
    "evisa_30days": (Decimal("49.00"), Decimal("0.00")),
    "evisa_1year": (Decimal("88.00"), Decimal("0.00")),
    "evisa_5year": (Decimal("120.00"), Decimal("0.00")),
    "evisa_business": (Decimal("99.00"), Decimal("0.00")),
    "evisa_medical": (Decimal("89.00"), Decimal("0.00")),
    # Apostille
    "apostille_marriage": (Decimal("45.00"), Decimal("0.00")),
    "apostille_birth": (Decimal("45.00"), Decimal("0.00")),
    "apostille_death": (Decimal("45.00"), Decimal("0.00")),
    "apostille": (Decimal("45.00"), Decimal("0.00")),
    # Others
    "uk_passport_renewal": (Decimal("89.00"), Decimal("0.00")),
    "morocco_turkey_evisa": (Decimal("55.00"), Decimal("0.00")),
    "express_file": (Decimal("35.00"), Decimal("0.00")),
    # No category
    "pan_card": (Decimal("39.00"), Decimal("0.00")),
    # Assessment product (OCI category)
    "document_audit": (Decimal("15.00"), Decimal("15.00")),
}

# Optional express plan fees for core OCI rows.
EXPRESS_FEES = {
    "new_oci": Decimal("119.00"),
    "oci_renewal": Decimal("105.00"),
    "oci_through_spouse": Decimal("129.00"),
    "oci_link_passport": Decimal("89.00"),
    "e_oci": Decimal("99.00"),
    "oci_surrender_bundle": Decimal("189.00"),
}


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


def _ensure_express_plan(FeePlan, service, fee: Decimal) -> None:
    plan = FeePlan.objects.filter(service=service, plan_code="express").order_by("id").first()
    if plan:
        plan.label = "Express"
        plan.fee = fee
        plan.is_default = False
        plan.is_active = True
        plan.save(update_fields=["label", "fee", "is_default", "is_active", "updated_at"])
        return
    FeePlan.objects.create(
        service=service,
        plan_code="express",
        label="Express",
        fee=fee,
        is_default=False,
        is_active=True,
        display_order=2,
    )


def forwards(apps, schema_editor):
    Category = apps.get_model("core", "Category")
    Service = apps.get_model("core", "Service")
    FeePlan = apps.get_model("core", "FeePlan")

    oci_category, _ = Category.objects.get_or_create(
        slug="oci",
        defaults={"name": "OCI", "display_order": 10, "is_active": True},
    )
    if not oci_category.is_active or oci_category.name != "OCI":
        oci_category.name = "OCI"
        oci_category.is_active = True
        oci_category.save(update_fields=["name", "is_active", "updated_at"])

    # Keep Assessment searchable under OCI.
    assessment = Service.objects.filter(service_type="document_audit").order_by("id").first()
    fee, audit = SERVICE_PRICING["document_audit"]
    if assessment is None:
        assessment = Service.objects.create(
            service_name="Assessment",
            description="Document assessment / early pre-check for OCI applications.",
            base_fee=fee,
            government_fee=Decimal("0.00"),
            total_fee=fee,
            audit_fee=audit,
            service_type="document_audit",
            category=oci_category,
            is_active=True,
        )
    else:
        assessment.service_name = "Assessment"
        assessment.description = "Document assessment / early pre-check for OCI applications."
        assessment.base_fee = fee
        assessment.total_fee = fee
        assessment.audit_fee = audit
        assessment.government_fee = Decimal("0.00")
        assessment.category = oci_category
        assessment.is_active = True
        assessment.save(
            update_fields=[
                "service_name",
                "description",
                "base_fee",
                "total_fee",
                "audit_fee",
                "government_fee",
                "category",
                "is_active",
                "updated_at",
            ]
        )
    _ensure_standard_plan(FeePlan, assessment, fee)

    for service in Service.objects.filter(is_active=True).order_by("id"):
        pricing = SERVICE_PRICING.get(service.service_type)
        if not pricing:
            continue
        service_fee, audit_fee = pricing
        service.base_fee = service_fee
        service.total_fee = service_fee
        service.government_fee = Decimal("0.00")
        service.audit_fee = audit_fee
        if service.service_type == "document_audit":
            service.category = oci_category
        service.save(
            update_fields=[
                "base_fee",
                "total_fee",
                "government_fee",
                "audit_fee",
                "category",
                "updated_at",
            ]
            if service.service_type == "document_audit"
            else ["base_fee", "total_fee", "government_fee", "audit_fee", "updated_at"]
        )
        _ensure_standard_plan(FeePlan, service, service_fee)
        express_fee = EXPRESS_FEES.get(service.service_type)
        if express_fee is not None:
            _ensure_express_plan(FeePlan, service, express_fee)


def backwards(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0073_seed_apostille_certificate_services"),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
