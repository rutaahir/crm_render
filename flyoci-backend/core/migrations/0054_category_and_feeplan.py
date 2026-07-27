from decimal import Decimal

from django.db import migrations, models
import django.db.models.deletion


CATEGORY_SEED = [
    ("oci", "OCI", 10),
    ("evisa", "e-Visa", 20),
    ("passport", "Passport", 30),
    ("apostille", "Apostille", 40),
    ("audit", "Document Audit", 50),
    ("other", "Other", 90),
]


def seed_categories_and_repoint_services(apps, schema_editor):
    Category = apps.get_model("core", "Category")
    Service = apps.get_model("core", "Service")

    slug_to_id = {}
    for slug, name, order in CATEGORY_SEED:
        row, _ = Category.objects.get_or_create(
            slug=slug,
            defaults={"name": name, "display_order": order, "is_active": True},
        )
        if row.name != name or row.display_order != order:
            row.name = name
            row.display_order = order
            row.save(update_fields=["name", "display_order", "updated_at"])
        slug_to_id[slug] = row.id

    # Capture any unexpected legacy CharField values still in category_legacy.
    for service in Service.objects.all():
        legacy = (getattr(service, "category_legacy", None) or "").strip().lower()
        if not legacy:
            # derive from service_type
            st = (service.service_type or "").strip().lower()
            if st == "document_audit":
                legacy = "audit"
            elif st == "apostille":
                legacy = "apostille"
            elif st == "passport_renewal":
                legacy = "passport"
            elif st.startswith("evisa"):
                legacy = "evisa"
            elif "oci" in st:
                legacy = "oci"
            else:
                legacy = "other"
        if legacy not in slug_to_id:
            cat = Category.objects.create(
                slug=legacy[:64],
                name=legacy.replace("_", " ").title()[:64],
                display_order=999,
                is_active=True,
            )
            slug_to_id[legacy] = cat.id
        service.category_id = slug_to_id[legacy]
        service.save(update_fields=["category_id"])


def seed_fee_plans(apps, schema_editor):
    Service = apps.get_model("core", "Service")
    FeePlan = apps.get_model("core", "FeePlan")
    for service in Service.objects.all():
        FeePlan.objects.update_or_create(
            service=service,
            plan_code="standard",
            defaults={
                "label": "Standard",
                "fee": service.total_fee,
                "is_default": True,
                "is_active": True,
                "display_order": 1,
            },
        )


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0053_documentrequirement"),
    ]

    operations = [
        migrations.CreateModel(
            name="Category",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=64)),
                ("slug", models.SlugField(max_length=64, unique=True)),
                ("display_order", models.PositiveIntegerField(db_index=True, default=0)),
                ("is_active", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name": "Category",
                "verbose_name_plural": "Categories",
                "db_table": "service_categories",
                "ordering": ["display_order", "name"],
            },
        ),
        # Keep old CharField under a temporary name while we attach the FK.
        migrations.RenameField(
            model_name="service",
            old_name="category",
            new_name="category_legacy",
        ),
        migrations.AddField(
            model_name="service",
            name="category",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="services",
                to="core.category",
            ),
        ),
        migrations.RunPython(seed_categories_and_repoint_services, noop_reverse),
        migrations.RemoveField(
            model_name="service",
            name="category_legacy",
        ),
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name="FeePlan",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("plan_code", models.CharField(max_length=64)),
                        ("label", models.CharField(max_length=128)),
                        ("fee", models.DecimalField(decimal_places=2, max_digits=10)),
                        ("is_default", models.BooleanField(default=False)),
                        ("is_active", models.BooleanField(default=True)),
                        ("display_order", models.PositiveIntegerField(db_index=True, default=0)),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        ("updated_at", models.DateTimeField(auto_now=True)),
                        (
                            "service",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="fee_plans",
                                to="core.service",
                            ),
                        ),
                    ],
                    options={
                        "verbose_name": "Fee plan",
                        "verbose_name_plural": "Fee plans",
                        "db_table": "fee_plans",
                        "ordering": ["display_order", "id"],
                    },
                ),
                migrations.AddConstraint(
                    model_name="feeplan",
                    constraint=models.UniqueConstraint(fields=("service", "plan_code"), name="uniq_fee_plan_service_code"),
                ),
            ],
            database_operations=[
                migrations.RunSQL(
                    sql="""
                    CREATE TABLE IF NOT EXISTS fee_plans (
                        id bigint NOT NULL AUTO_INCREMENT PRIMARY KEY,
                        plan_code varchar(64) NOT NULL,
                        label varchar(128) NOT NULL,
                        fee decimal(10,2) NOT NULL,
                        is_default bool NOT NULL,
                        is_active bool NOT NULL,
                        display_order integer unsigned NOT NULL,
                        created_at datetime(6) NOT NULL,
                        updated_at datetime(6) NOT NULL,
                        service_id bigint NOT NULL,
                        CONSTRAINT uniq_fee_plan_service_code UNIQUE (service_id, plan_code)
                    );
                    """,
                    reverse_sql="DROP TABLE IF EXISTS fee_plans;",
                ),
                migrations.RunSQL(
                    sql="""
                    SELECT COUNT(*) INTO @fk_exists FROM information_schema.TABLE_CONSTRAINTS
                    WHERE TABLE_SCHEMA = DATABASE()
                      AND TABLE_NAME = 'fee_plans'
                      AND CONSTRAINT_TYPE = 'FOREIGN KEY'
                      AND CONSTRAINT_NAME = 'fee_plans_service_id_fk';
                    SET @sql = IF(@fk_exists = 0,
                      'ALTER TABLE fee_plans ADD CONSTRAINT fee_plans_service_id_fk FOREIGN KEY (service_id) REFERENCES services (id)',
                      'SELECT 1');
                    PREPARE stmt FROM @sql;
                    EXECUTE stmt;
                    DEALLOCATE PREPARE stmt;
                    """,
                    reverse_sql="""
                    ALTER TABLE fee_plans DROP FOREIGN KEY fee_plans_service_id_fk;
                    """,
                ),
            ],
        ),
        migrations.RunPython(seed_fee_plans, noop_reverse),
        migrations.AddField(
            model_name="application",
            name="fee_plan_code",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="application",
            name="fee_plan_fee_pence",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="order",
            name="fee_plan_code",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
    ]
