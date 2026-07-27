from decimal import Decimal

from django.db import migrations, models
import django.db.models.deletion


DEFAULT_COPY = {
    "evisa_1year": {
        "label": "1-Year Indian Tourist e-Visa",
        "entries": "Multiple",
        "max_stay": "180 Days",
        "validity": "1 Year",
        "travel_purpose": "Tourism",
        "display_order": 10,
    },
    "evisa_5year": {
        "label": "5-Year Indian Tourist e-Visa",
        "entries": "Multiple",
        "max_stay": "180 Days",
        "validity": "5 Years",
        "travel_purpose": "Tourism",
        "display_order": 20,
    },
}


def seed_visa_options(apps, schema_editor):
    OriginCountry = apps.get_model("core", "OriginCountry")
    Service = apps.get_model("core", "Service")
    OriginCountryVisaOption = apps.get_model("core", "OriginCountryVisaOption")

    services = {
        svc.service_type: svc
        for svc in Service.objects.filter(service_type__in=list(DEFAULT_COPY.keys()), is_active=True)
    }
    if not services:
        return

    for country in OriginCountry.objects.all().iterator():
        for service_type, meta in DEFAULT_COPY.items():
            service = services.get(service_type)
            if not service:
                continue
            fee = getattr(service, "total_fee", None) or Decimal("0.00")
            OriginCountryVisaOption.objects.update_or_create(
                origin_country_id=country.id,
                service_id=service.id,
                defaults={
                    "label": meta["label"],
                    "fee": fee,
                    "entries": meta["entries"],
                    "max_stay": meta["max_stay"],
                    "validity": meta["validity"],
                    "travel_purpose": meta["travel_purpose"],
                    "display_order": meta["display_order"],
                    "is_active": True,
                },
            )


def unseed_visa_options(apps, schema_editor):
    OriginCountryVisaOption = apps.get_model("core", "OriginCountryVisaOption")
    OriginCountryVisaOption.objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0062_homepage_module"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name="OriginCountryVisaOption",
                    fields=[
                        (
                            "id",
                            models.BigAutoField(
                                auto_created=True,
                                primary_key=True,
                                serialize=False,
                                verbose_name="ID",
                            ),
                        ),
                        ("label", models.CharField(max_length=160)),
                        ("fee", models.DecimalField(decimal_places=2, max_digits=10)),
                        ("entries", models.CharField(blank=True, default="", max_length=64)),
                        ("max_stay", models.CharField(blank=True, default="", max_length=64)),
                        ("validity", models.CharField(blank=True, default="", max_length=64)),
                        (
                            "travel_purpose",
                            models.CharField(blank=True, default="Tourism", max_length=64),
                        ),
                        ("display_order", models.PositiveIntegerField(db_index=True, default=0)),
                        ("is_active", models.BooleanField(db_index=True, default=True)),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        ("updated_at", models.DateTimeField(auto_now=True)),
                        (
                            "origin_country",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="visa_options",
                                to="core.origincountry",
                            ),
                        ),
                        (
                            "service",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="origin_country_visa_options",
                                to="core.service",
                            ),
                        ),
                    ],
                    options={
                        "verbose_name": "Origin country visa option",
                        "verbose_name_plural": "Origin country visa options",
                        "db_table": "origin_country_visa_options",
                        "ordering": ["display_order", "id"],
                    },
                ),
                migrations.AddConstraint(
                    model_name="origincountryvisaoption",
                    constraint=models.UniqueConstraint(
                        fields=("origin_country", "service"),
                        name="uniq_origin_country_visa_option_service",
                    ),
                ),
            ],
            database_operations=[
                migrations.RunSQL(
                    sql="""
                    DROP TABLE IF EXISTS origin_country_visa_options;
                    CREATE TABLE origin_country_visa_options (
                        id bigint NOT NULL AUTO_INCREMENT PRIMARY KEY,
                        label varchar(160) NOT NULL,
                        fee numeric(10, 2) NOT NULL,
                        entries varchar(64) NOT NULL DEFAULT '',
                        max_stay varchar(64) NOT NULL DEFAULT '',
                        validity varchar(64) NOT NULL DEFAULT '',
                        travel_purpose varchar(64) NOT NULL DEFAULT 'Tourism',
                        display_order integer unsigned NOT NULL DEFAULT 0,
                        is_active bool NOT NULL DEFAULT 1,
                        created_at datetime(6) NOT NULL,
                        updated_at datetime(6) NOT NULL,
                        origin_country_id int NOT NULL,
                        service_id bigint NOT NULL,
                        INDEX origin_country_visa_options_display_order_idx (display_order),
                        INDEX origin_country_visa_options_is_active_idx (is_active),
                        INDEX origin_country_visa_options_country_idx (origin_country_id),
                        INDEX origin_country_visa_options_service_idx (service_id),
                        UNIQUE KEY uniq_origin_country_visa_option_service (origin_country_id, service_id),
                        CONSTRAINT origin_country_visa_options_country_fk
                            FOREIGN KEY (origin_country_id) REFERENCES origin_countries (id)
                            ON DELETE CASCADE,
                        CONSTRAINT origin_country_visa_options_service_fk
                            FOREIGN KEY (service_id) REFERENCES services (id)
                            ON DELETE RESTRICT
                    );
                    """,
                    reverse_sql="DROP TABLE IF EXISTS origin_country_visa_options;",
                ),
            ],
        ),
        migrations.RunPython(seed_visa_options, unseed_visa_options),
    ]
