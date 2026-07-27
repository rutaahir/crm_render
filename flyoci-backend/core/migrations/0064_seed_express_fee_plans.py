from decimal import Decimal, ROUND_HALF_UP

from django.db import migrations


def seed_express_fee_plans(apps, schema_editor):
    Service = apps.get_model("core", "Service")
    FeePlan = apps.get_model("core", "FeePlan")

    skip_types = {"document_audit", "evisa_1year", "evisa_5year"}
    for service in Service.objects.filter(is_active=True).exclude(service_type__in=skip_types):
        if FeePlan.objects.filter(service=service, plan_code="express").exists():
            continue

        default_plan = (
            FeePlan.objects.filter(service=service, is_active=True, is_default=True).order_by("display_order", "id").first()
            or FeePlan.objects.filter(service=service, is_active=True).order_by("display_order", "id").first()
        )
        base_fee = Decimal(str(default_plan.fee)) if default_plan else Decimal(str(service.total_fee or 0))
        if base_fee <= 0:
            continue

        # Express ≈ 35% uplift, rounded to nearest pound (admin can edit later)
        express_fee = (base_fee * Decimal("1.35")).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        if express_fee <= base_fee:
            express_fee = base_fee + Decimal("30")

        max_order = (
            FeePlan.objects.filter(service=service).order_by("-display_order").values_list("display_order", flat=True).first()
            or 0
        )
        FeePlan.objects.create(
            service=service,
            plan_code="express",
            label="Express Service",
            fee=express_fee,
            is_default=False,
            is_active=True,
            display_order=max_order + 1,
        )


def unseed_express_fee_plans(apps, schema_editor):
    FeePlan = apps.get_model("core", "FeePlan")
    FeePlan.objects.filter(plan_code="express").delete()


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0063_origincountryvisaoption"),
    ]

    operations = [
        migrations.RunPython(seed_express_fee_plans, unseed_express_fee_plans),
    ]
