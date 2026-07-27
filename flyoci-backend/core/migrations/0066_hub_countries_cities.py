from django.db import migrations, models
import django.db.models.deletion


COUNTRIES = [
    ("USA", "usa", "USD", "$", 10),
    ("UK", "uk", "GBP", "£", 20),
    ("India", "india", "INR", "₹", 30),
    ("Canada", "canada", "CAD", "C$", 40),
    ("Dubai", "dubai", "AED", "AED", 50),
    ("New Zealand", "new-zealand", "NZD", "NZ$", 60),
    ("Mauritius", "mauritius", "MUR", "Rs", 70),
    ("Australia", "australia", "AUD", "A$", 80),
    ("Malaysia", "malaysia", "MYR", "RM", 90),
    ("Singapore", "singapore", "SGD", "S$", 100),
    ("Germany", "germany", "EUR", "€", 110),
    ("Ireland", "ireland", "EUR", "€", 120),
    ("Netherlands", "netherlands", "EUR", "€", 130),
]

CITIES = {
    "usa": [
        ("Houston", "houston", 10),
        ("New York", "new-york", 20),
        ("Los Angeles", "los-angeles", 30),
        ("Chicago", "chicago", 40),
        ("Dallas", "dallas", 50),
        ("Washington", "washington", 60),
        ("Boston", "boston", 70),
        ("Atlanta", "atlanta", 80),
        ("Seattle", "seattle", 90),
    ],
    "uk": [
        ("London", "london", 10),
        ("Birmingham", "birmingham", 20),
        ("Manchester", "manchester", 30),
        ("Edinburgh", "edinburgh", 40),
        ("Leicester", "leicester", 50),
        ("Luton", "luton", 60),
        ("Coventry", "coventry", 70),
        ("Bradford", "bradford", 80),
        ("Scotland", "scotland", 90),
    ],
    "australia": [
        ("Melbourne", "melbourne", 10),
        ("Sydney", "sydney", 20),
    ],
    "canada": [
        ("Ontario", "ontario", 10),
        ("Vancouver", "vancouver", 20),
        ("Calgary", "calgary", 30),
        ("Ottawa", "ottawa", 40),
    ],
}


def seed_hub_locations(apps, schema_editor):
    Country = apps.get_model("core", "Country")
    City = apps.get_model("core", "City")

    for name, slug, currency_code, currency_symbol, display_order in COUNTRIES:
        Country.objects.update_or_create(
            slug=slug,
            defaults={
                "name": name,
                "currency_code": currency_code,
                "currency_symbol": currency_symbol,
                "is_active": True,
                "display_order": display_order,
            },
        )

    for country_slug, cities in CITIES.items():
        country = Country.objects.filter(slug=country_slug).first()
        if not country:
            continue
        for name, slug, display_order in cities:
            City.objects.update_or_create(
                slug=slug,
                defaults={
                    "country_id": country.id,
                    "name": name,
                    "is_active": True,
                    "display_order": display_order,
                },
            )


def unseed_hub_locations(apps, schema_editor):
    Country = apps.get_model("core", "Country")
    City = apps.get_model("core", "City")
    City.objects.all().delete()
    Country.objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0065_service_reminder"),
    ]

    operations = [
        migrations.CreateModel(
            name="Country",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=120)),
                ("slug", models.SlugField(max_length=64, unique=True)),
                ("currency_code", models.CharField(default="USD", max_length=8)),
                ("currency_symbol", models.CharField(default="$", max_length=8)),
                ("is_active", models.BooleanField(db_index=True, default=True)),
                ("display_order", models.PositiveIntegerField(db_index=True, default=0)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name": "Service hub country",
                "verbose_name_plural": "Service hub countries",
                "db_table": "hub_countries",
                "ordering": ["display_order", "name"],
            },
        ),
        migrations.CreateModel(
            name="City",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=120)),
                ("slug", models.SlugField(max_length=64, unique=True)),
                ("is_active", models.BooleanField(db_index=True, default=True)),
                ("display_order", models.PositiveIntegerField(db_index=True, default=0)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "country",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="cities",
                        to="core.country",
                    ),
                ),
            ],
            options={
                "verbose_name": "Service hub city",
                "verbose_name_plural": "Service hub cities",
                "db_table": "hub_cities",
                "ordering": ["display_order", "name"],
            },
        ),
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name="CountryServiceOffering",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("govt_fee", models.DecimalField(blank=True, decimal_places=2, max_digits=10, null=True)),
                        ("service_fee", models.DecimalField(decimal_places=2, default=0, max_digits=10)),
                        ("processing_time", models.CharField(blank=True, default="", max_length=64)),
                        ("validity", models.CharField(blank=True, default="", max_length=64)),
                        ("is_popular", models.BooleanField(default=False)),
                        ("is_active", models.BooleanField(db_index=True, default=True)),
                        ("display_order", models.PositiveIntegerField(db_index=True, default=0)),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        ("updated_at", models.DateTimeField(auto_now=True)),
                        (
                            "country",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="service_offerings",
                                to="core.country",
                            ),
                        ),
                        (
                            "service",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="country_offerings",
                                to="core.service",
                            ),
                        ),
                    ],
                    options={
                        "verbose_name": "Country service offering",
                        "verbose_name_plural": "Country service offerings",
                        "db_table": "hub_country_service_offerings",
                        "ordering": ["display_order", "id"],
                    },
                ),
                migrations.AddConstraint(
                    model_name="countryserviceoffering",
                    constraint=models.UniqueConstraint(
                        fields=("country", "service"),
                        name="uniq_hub_country_service_offering",
                    ),
                ),
            ],
            database_operations=[
                migrations.RunSQL(
                    sql="""
                    DROP TABLE IF EXISTS hub_country_service_offerings;
                    CREATE TABLE hub_country_service_offerings (
                        id bigint NOT NULL AUTO_INCREMENT PRIMARY KEY,
                        govt_fee numeric(10, 2) NULL,
                        service_fee numeric(10, 2) NOT NULL DEFAULT 0,
                        processing_time varchar(64) NOT NULL DEFAULT '',
                        validity varchar(64) NOT NULL DEFAULT '',
                        is_popular bool NOT NULL DEFAULT 0,
                        is_active bool NOT NULL DEFAULT 1,
                        display_order integer unsigned NOT NULL DEFAULT 0,
                        created_at datetime(6) NOT NULL,
                        updated_at datetime(6) NOT NULL,
                        country_id bigint NOT NULL,
                        service_id bigint NOT NULL,
                        INDEX hub_country_offerings_is_active_idx (is_active),
                        INDEX hub_country_offerings_display_order_idx (display_order),
                        INDEX hub_country_offerings_country_idx (country_id),
                        INDEX hub_country_offerings_service_idx (service_id),
                        UNIQUE KEY uniq_hub_country_service_offering (country_id, service_id),
                        CONSTRAINT hub_country_offerings_country_fk
                            FOREIGN KEY (country_id) REFERENCES hub_countries (id)
                            ON DELETE CASCADE,
                        CONSTRAINT hub_country_offerings_service_fk
                            FOREIGN KEY (service_id) REFERENCES services (id)
                            ON DELETE RESTRICT
                    );
                    """,
                    reverse_sql="DROP TABLE IF EXISTS hub_country_service_offerings;",
                ),
            ],
        ),
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name="CityServiceOffering",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("govt_fee", models.DecimalField(blank=True, decimal_places=2, max_digits=10, null=True)),
                        ("service_fee", models.DecimalField(decimal_places=2, default=0, max_digits=10)),
                        ("processing_time", models.CharField(blank=True, default="", max_length=64)),
                        ("validity", models.CharField(blank=True, default="", max_length=64)),
                        ("is_popular", models.BooleanField(default=False)),
                        ("is_active", models.BooleanField(db_index=True, default=True)),
                        ("display_order", models.PositiveIntegerField(db_index=True, default=0)),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        ("updated_at", models.DateTimeField(auto_now=True)),
                        (
                            "city",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="service_offerings",
                                to="core.city",
                            ),
                        ),
                        (
                            "service",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="city_offerings",
                                to="core.service",
                            ),
                        ),
                    ],
                    options={
                        "verbose_name": "City service offering",
                        "verbose_name_plural": "City service offerings",
                        "db_table": "hub_city_service_offerings",
                        "ordering": ["display_order", "id"],
                    },
                ),
                migrations.AddConstraint(
                    model_name="cityserviceoffering",
                    constraint=models.UniqueConstraint(
                        fields=("city", "service"),
                        name="uniq_hub_city_service_offering",
                    ),
                ),
            ],
            database_operations=[
                migrations.RunSQL(
                    sql="""
                    DROP TABLE IF EXISTS hub_city_service_offerings;
                    CREATE TABLE hub_city_service_offerings (
                        id bigint NOT NULL AUTO_INCREMENT PRIMARY KEY,
                        govt_fee numeric(10, 2) NULL,
                        service_fee numeric(10, 2) NOT NULL DEFAULT 0,
                        processing_time varchar(64) NOT NULL DEFAULT '',
                        validity varchar(64) NOT NULL DEFAULT '',
                        is_popular bool NOT NULL DEFAULT 0,
                        is_active bool NOT NULL DEFAULT 1,
                        display_order integer unsigned NOT NULL DEFAULT 0,
                        created_at datetime(6) NOT NULL,
                        updated_at datetime(6) NOT NULL,
                        city_id bigint NOT NULL,
                        service_id bigint NOT NULL,
                        INDEX hub_city_offerings_is_active_idx (is_active),
                        INDEX hub_city_offerings_display_order_idx (display_order),
                        INDEX hub_city_offerings_city_idx (city_id),
                        INDEX hub_city_offerings_service_idx (service_id),
                        UNIQUE KEY uniq_hub_city_service_offering (city_id, service_id),
                        CONSTRAINT hub_city_offerings_city_fk
                            FOREIGN KEY (city_id) REFERENCES hub_cities (id)
                            ON DELETE CASCADE,
                        CONSTRAINT hub_city_offerings_service_fk
                            FOREIGN KEY (service_id) REFERENCES services (id)
                            ON DELETE RESTRICT
                    );
                    """,
                    reverse_sql="DROP TABLE IF EXISTS hub_city_service_offerings;",
                ),
            ],
        ),
        migrations.RunPython(seed_hub_locations, unseed_hub_locations),
    ]
