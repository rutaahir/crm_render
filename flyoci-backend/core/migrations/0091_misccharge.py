import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0090_countryserviceoffering_audit_fee_and_pricing_country"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name="MiscCharge",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("description", models.CharField(max_length=500)),
                        ("amount_pence", models.PositiveIntegerField()),
                        (
                            "status",
                            models.CharField(
                                choices=[
                                    ("draft", "Draft"),
                                    ("sent", "Sent"),
                                    ("paid", "Paid"),
                                    ("cancelled", "Cancelled"),
                                ],
                                db_index=True,
                                default="draft",
                                max_length=20,
                            ),
                        ),
                        ("sent_at", models.DateTimeField(blank=True, null=True)),
                        ("paid_at", models.DateTimeField(blank=True, null=True)),
                        ("stripe_session_id", models.CharField(blank=True, max_length=255)),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        ("updated_at", models.DateTimeField(auto_now=True)),
                        (
                            "application",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="misc_charges",
                                to="core.application",
                            ),
                        ),
                        (
                            "created_by",
                            models.ForeignKey(
                                blank=True,
                                null=True,
                                on_delete=django.db.models.deletion.SET_NULL,
                                related_name="misc_charges_created",
                                to="core.user",
                            ),
                        ),
                    ],
                    options={
                        "db_table": "misc_charges",
                        "ordering": ["-created_at"],
                    },
                ),
                migrations.AddIndex(
                    model_name="misccharge",
                    index=models.Index(fields=["status", "-created_at"], name="misc_chg_status_crt_idx"),
                ),
                migrations.AddIndex(
                    model_name="misccharge",
                    index=models.Index(fields=["application", "status"], name="misc_chg_app_status_idx"),
                ),
            ],
            database_operations=[
                # applications.id is INT; users.id is BIGINT — Django AutoField FKs would mismatch.
                migrations.RunSQL(
                    sql=[
                        "DROP TABLE IF EXISTS `misc_charges`",
                        """
                        CREATE TABLE `misc_charges` (
                          `id` bigint NOT NULL AUTO_INCREMENT,
                          `description` varchar(500) NOT NULL,
                          `amount_pence` integer UNSIGNED NOT NULL,
                          `status` varchar(20) NOT NULL,
                          `sent_at` datetime(6) NULL,
                          `paid_at` datetime(6) NULL,
                          `stripe_session_id` varchar(255) NOT NULL,
                          `created_at` datetime(6) NOT NULL,
                          `updated_at` datetime(6) NOT NULL,
                          `application_id` integer NOT NULL,
                          `created_by_id` bigint NULL,
                          PRIMARY KEY (`id`),
                          KEY `misc_chg_status_idx` (`status`),
                          KEY `misc_chg_status_crt_idx` (`status`, `created_at`),
                          KEY `misc_chg_app_status_idx` (`application_id`, `status`),
                          KEY `misc_chg_created_by_idx` (`created_by_id`),
                          CONSTRAINT `misc_charges_application_id_fk`
                            FOREIGN KEY (`application_id`) REFERENCES `applications` (`id`),
                          CONSTRAINT `misc_charges_created_by_id_fk`
                            FOREIGN KEY (`created_by_id`) REFERENCES `users` (`id`)
                        )
                        """,
                    ],
                    reverse_sql=[
                        "DROP TABLE IF EXISTS `misc_charges`",
                    ],
                ),
            ],
        ),
    ]
