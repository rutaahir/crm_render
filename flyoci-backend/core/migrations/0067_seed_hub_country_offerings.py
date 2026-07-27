from decimal import Decimal

from django.db import migrations


# Hub pages show consular docs services — skip e-Visa (nationality pages) and express add-on.
HUB_SERVICE_TYPES = ("new_oci", "oci_renewal", "oci_update", "passport_renewal", "apostille")


def seed_country_offerings(apps, schema_editor):
    Country = apps.get_model("core", "Country")
    Service = apps.get_model("core", "Service")
    CountryServiceOffering = apps.get_model("core", "CountryServiceOffering")

    services = list(
        Service.objects.filter(is_active=True, service_type__in=HUB_SERVICE_TYPES).order_by("id")
    )
    if not services:
        # Fallback: any active non-evisa service
        services = list(
            Service.objects.filter(is_active=True)
            .exclude(service_type__startswith="evisa")
            .exclude(service_type="express")
            .order_by("id")
        )
    if not services:
        return

    popular_id = None
    for svc in services:
        if svc.service_type == "new_oci":
            popular_id = svc.id
            break
    if popular_id is None:
        popular_id = services[0].id

    for country in Country.objects.all().iterator():
        for index, svc in enumerate(services, start=1):
            govt = getattr(svc, "government_fee", None)
            service_fee = getattr(svc, "total_fee", None) or getattr(svc, "base_fee", None) or Decimal("0")
            # Prefer service fee portion when total includes govt
            base = getattr(svc, "base_fee", None)
            if base is not None:
                service_fee = base
            CountryServiceOffering.objects.update_or_create(
                country_id=country.id,
                service_id=svc.id,
                defaults={
                    "govt_fee": govt if govt not in (None, Decimal("0"), Decimal("0.00")) else None,
                    "service_fee": service_fee or Decimal("0"),
                    "processing_time": "",
                    "validity": "Lifelong" if "oci" in (svc.service_type or "") else "",
                    "is_popular": svc.id == popular_id,
                    "is_active": True,
                    "display_order": index * 10,
                },
            )


def unseed_country_offerings(apps, schema_editor):
    CountryServiceOffering = apps.get_model("core", "CountryServiceOffering")
    CountryServiceOffering.objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0066_hub_countries_cities"),
    ]

    operations = [
        migrations.RunPython(seed_country_offerings, unseed_country_offerings),
    ]
