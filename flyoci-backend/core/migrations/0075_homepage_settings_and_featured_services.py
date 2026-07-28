"""Homepage settings singleton + Service.show_on_homepage for pricing teaser."""

from django.db import migrations, models


def seed_homepage_settings_and_featured(apps, schema_editor):
    HomepageSettings = apps.get_model("core", "HomepageSettings")
    Service = apps.get_model("core", "Service")

    HomepageSettings.objects.get_or_create(
        id=1,
        defaults={
            "pricing_preview_count": 6,
            "pricing_title": "Our services & fees",
            "pricing_subtitle": "Transparent pricing, clearly separated from government fees where they apply.",
        },
    )

    # Feature first 6 active non-assessment services if none are marked yet.
    if not Service.objects.filter(show_on_homepage=True, is_active=True).exists():
        qs = (
            Service.objects.filter(is_active=True)
            .exclude(service_type="document_audit")
            .select_related("category")
            .order_by("category__display_order", "service_name", "id")
        )
        for row in qs[:6]:
            row.show_on_homepage = True
            row.save(update_fields=["show_on_homepage"])


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0074_seed_service_pricing_and_oci_assessment"),
    ]

    operations = [
        migrations.CreateModel(
            name="HomepageSettings",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "pricing_preview_count",
                    models.PositiveIntegerField(
                        default=6,
                        help_text="How many service fee cards to show on the homepage pricing teaser.",
                    ),
                ),
                (
                    "pricing_title",
                    models.CharField(blank=True, default="Our services & fees", max_length=160),
                ),
                (
                    "pricing_subtitle",
                    models.CharField(
                        blank=True,
                        default="Transparent pricing, clearly separated from government fees where they apply.",
                        max_length=320,
                    ),
                ),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name": "Homepage settings",
                "verbose_name_plural": "Homepage settings",
                "db_table": "homepage_settings",
            },
        ),
        migrations.AddField(
            model_name="service",
            name="show_on_homepage",
            field=models.BooleanField(
                db_index=True,
                default=False,
                help_text="Include this service in the homepage pricing teaser (limited by homepage preview count).",
            ),
        ),
        migrations.RunPython(seed_homepage_settings_and_featured, noop_reverse),
    ]
