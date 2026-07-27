from django.db import migrations, models
import django.db.models.deletion


def seed_origin_countries(apps, schema_editor):
    OriginCountry = apps.get_model("core", "OriginCountry")
    Service = apps.get_model("core", "Service")

    evisa = (
        Service.objects.filter(service_type__startswith="evisa", is_active=True)
        .order_by("id")
        .first()
    )

    rows = [
        {
            "country_code": "USA",
            "name": "United States",
            "service_label": "Indian e-Visa",
            "secondary_label": "United States services",
            "secondary_href": "/services",
            "image_url": "https://images.unsplash.com/photo-1485738422979-f5c462d49f74?auto=format&fit=crop&w=480&q=80",
            "display_order": 10,
        },
        {
            "country_code": "UK",
            "name": "United Kingdom",
            "service_label": "Indian e-Visa",
            "secondary_label": "United Kingdom services",
            "secondary_href": "/services",
            "image_url": "https://images.unsplash.com/photo-1513635269975-59663e0ac1bd?auto=format&fit=crop&w=480&q=80",
            "display_order": 20,
        },
        {
            "country_code": "CA",
            "name": "Canada",
            "service_label": "Indian e-Visa",
            "image_url": "https://images.unsplash.com/photo-1517935706615-2717063c2225?auto=format&fit=crop&w=480&q=80",
            "display_order": 30,
        },
        {
            "country_code": "UAE",
            "name": "UAE",
            "service_label": "Indian e-Visa",
            "image_url": "https://images.unsplash.com/photo-1512453979798-5ea266f8880c?auto=format&fit=crop&w=480&q=80",
            "display_order": 40,
        },
        {
            "country_code": "MY",
            "name": "Malaysia",
            "service_label": "Indian e-Visa",
            "image_url": "https://images.unsplash.com/photo-1596422846543-75c6fc76491b?auto=format&fit=crop&w=480&q=80",
            "display_order": 50,
        },
        {
            "country_code": "AU",
            "name": "Australia",
            "service_label": "Indian e-Visa",
            "image_url": "https://images.unsplash.com/photo-1506973030872-02f554ba1c9b?auto=format&fit=crop&w=480&q=80",
            "display_order": 60,
        },
        {
            "country_code": "DE",
            "name": "Germany",
            "service_label": "Indian e-Visa",
            "image_url": "https://images.unsplash.com/photo-1467269204594-9661b134dd2b?auto=format&fit=crop&w=480&q=80",
            "display_order": 70,
        },
        {
            "country_code": "SL",
            "name": "Sri Lanka",
            "service_label": "Indian e-Visa",
            "secondary_label": "Sri Lanka services",
            "secondary_href": "/services",
            "image_url": "https://images.unsplash.com/photo-1580099905225-c0eeb93c5bdf?auto=format&fit=crop&w=480&q=80",
            "display_order": 80,
        },
    ]

    for row in rows:
        OriginCountry.objects.update_or_create(
            country_code=row["country_code"],
            defaults={
                "name": row["name"],
                "destination_code": "IN",
                "service_label": row["service_label"],
                "href": "/services/indian-evisa",
                "secondary_label": row.get("secondary_label", ""),
                "secondary_href": row.get("secondary_href", ""),
                "image_url": row["image_url"],
                "service_id": evisa.id if evisa else None,
                "display_order": row["display_order"],
                "is_active": True,
            },
        )


def unseed_origin_countries(apps, schema_editor):
    OriginCountry = apps.get_model("core", "OriginCountry")
    OriginCountry.objects.filter(
        country_code__in=["USA", "UK", "CA", "UAE", "MY", "AU", "DE", "SL"]
    ).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0058_blog_slug_length"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name="OriginCountry",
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
                        (
                            "country_code",
                            models.CharField(
                                help_text="Short code shown in badge, e.g. USA, UK, CA.",
                                max_length=8,
                            ),
                        ),
                        ("name", models.CharField(max_length=120)),
                        ("destination_code", models.CharField(default="IN", max_length=8)),
                        (
                            "service_label",
                            models.CharField(
                                blank=True,
                                default="Indian e-Visa",
                                help_text="Primary link label under the country name.",
                                max_length=120,
                            ),
                        ),
                        (
                            "href",
                            models.CharField(
                                blank=True,
                                default="/services/indian-evisa",
                                help_text="Primary CTA path. Overridden when a linked service is set.",
                                max_length=255,
                            ),
                        ),
                        ("secondary_label", models.CharField(blank=True, max_length=120)),
                        ("secondary_href", models.CharField(blank=True, max_length=255)),
                        (
                            "image",
                            models.ImageField(
                                blank=True, null=True, upload_to="origin-countries/"
                            ),
                        ),
                        (
                            "image_url",
                            models.URLField(
                                blank=True, help_text="Optional external thumbnail URL."
                            ),
                        ),
                        ("display_order", models.PositiveIntegerField(db_index=True, default=0)),
                        ("is_active", models.BooleanField(db_index=True, default=True)),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        ("updated_at", models.DateTimeField(auto_now=True)),
                        (
                            "service",
                            models.ForeignKey(
                                blank=True,
                                help_text="Optional linked catalog service — used to resolve href dynamically.",
                                null=True,
                                on_delete=django.db.models.deletion.SET_NULL,
                                related_name="origin_countries",
                                to="core.service",
                            ),
                        ),
                    ],
                    options={
                        "verbose_name": "Origin country",
                        "verbose_name_plural": "Origin countries",
                        "db_table": "origin_countries",
                        "ordering": ["display_order", "name"],
                    },
                ),
            ],
            database_operations=[
                migrations.RunSQL(
                    sql="""
                    DROP TABLE IF EXISTS origin_countries;
                    CREATE TABLE origin_countries (
                        id bigint NOT NULL AUTO_INCREMENT PRIMARY KEY,
                        country_code varchar(8) NOT NULL,
                        name varchar(120) NOT NULL,
                        destination_code varchar(8) NOT NULL DEFAULT 'IN',
                        service_label varchar(120) NOT NULL DEFAULT 'Indian e-Visa',
                        href varchar(255) NOT NULL DEFAULT '/services/indian-evisa',
                        secondary_label varchar(120) NOT NULL DEFAULT '',
                        secondary_href varchar(255) NOT NULL DEFAULT '',
                        image varchar(100) NULL,
                        image_url varchar(200) NOT NULL DEFAULT '',
                        display_order integer unsigned NOT NULL DEFAULT 0,
                        is_active bool NOT NULL DEFAULT 1,
                        created_at datetime(6) NOT NULL,
                        updated_at datetime(6) NOT NULL,
                        service_id bigint NULL,
                        INDEX origin_countries_display_order_idx (display_order),
                        INDEX origin_countries_is_active_idx (is_active),
                        CONSTRAINT origin_countries_service_id_fk
                            FOREIGN KEY (service_id) REFERENCES services (id)
                            ON DELETE SET NULL
                    );
                    """,
                    reverse_sql="DROP TABLE IF EXISTS origin_countries;",
                ),
            ],
        ),
        migrations.RunPython(seed_origin_countries, unseed_origin_countries),
    ]
