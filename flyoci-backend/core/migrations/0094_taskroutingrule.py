# Generated manually for MySQL INT/BIGINT compatibility.

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0093_staffleave"),
    ]

    operations = [
        migrations.RunSQL(
            sql="DROP TABLE IF EXISTS `task_routing_rules`;",
            reverse_sql=migrations.RunSQL.noop,
        ),
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name="TaskRoutingRule",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("name", models.CharField(blank=True, help_text="Optional label for admins.", max_length=120)),
                        (
                            "express_mode",
                            models.CharField(
                                choices=[
                                    ("any", "Any plan"),
                                    ("express_only", "Express / urgent only"),
                                    ("standard_only", "Standard only (non-express)"),
                                ],
                                db_index=True,
                                default="any",
                                max_length=20,
                            ),
                        ),
                        (
                            "task_type",
                            models.CharField(
                                blank=True,
                                default="",
                                help_text="Optional task stage filter (blank = any).",
                                max_length=50,
                            ),
                        ),
                        (
                            "case_type",
                            models.CharField(
                                blank=True,
                                default="",
                                help_text="Optional application case_type filter (blank = any).",
                                max_length=50,
                            ),
                        ),
                        (
                            "pricing_country_slug",
                            models.CharField(
                                blank=True,
                                default="",
                                help_text="Optional pricing country slug filter (blank = any).",
                                max_length=100,
                            ),
                        ),
                        (
                            "auto_assign",
                            models.BooleanField(
                                default=True,
                                help_text="When enabled, matching cases auto-assign to this staff.",
                            ),
                        ),
                        ("is_active", models.BooleanField(db_index=True, default=True)),
                        (
                            "priority",
                            models.PositiveIntegerField(
                                default=100,
                                help_text="Higher wins when multiple rules match equally.",
                            ),
                        ),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        ("updated_at", models.DateTimeField(auto_now=True)),
                        (
                            "category",
                            models.ForeignKey(
                                blank=True,
                                null=True,
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="routing_rules",
                                to="core.category",
                            ),
                        ),
                        (
                            "created_by",
                            models.ForeignKey(
                                blank=True,
                                null=True,
                                on_delete=django.db.models.deletion.SET_NULL,
                                related_name="routing_rules_created",
                                to="core.staffuser",
                            ),
                        ),
                        (
                            "service",
                            models.ForeignKey(
                                blank=True,
                                null=True,
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="routing_rules",
                                to="core.service",
                            ),
                        ),
                        (
                            "staff",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="routing_rules",
                                to="core.staffuser",
                            ),
                        ),
                    ],
                    options={
                        "verbose_name": "Task routing rule",
                        "verbose_name_plural": "Task routing rules",
                        "db_table": "task_routing_rules",
                        "ordering": ["-priority", "-id"],
                    },
                ),
                migrations.AddIndex(
                    model_name="taskroutingrule",
                    index=models.Index(
                        fields=["is_active", "auto_assign", "priority"],
                        name="task_routin_is_acti_be5a57_idx",
                    ),
                ),
            ],
            database_operations=[
                migrations.RunSQL(
                    sql="""
                    CREATE TABLE `task_routing_rules` (
                        `id` bigint NOT NULL AUTO_INCREMENT PRIMARY KEY,
                        `name` varchar(120) NOT NULL DEFAULT '',
                        `express_mode` varchar(20) NOT NULL,
                        `task_type` varchar(50) NOT NULL DEFAULT '',
                        `case_type` varchar(50) NOT NULL DEFAULT '',
                        `pricing_country_slug` varchar(100) NOT NULL DEFAULT '',
                        `auto_assign` bool NOT NULL,
                        `is_active` bool NOT NULL,
                        `priority` integer UNSIGNED NOT NULL,
                        `created_at` datetime(6) NOT NULL,
                        `updated_at` datetime(6) NOT NULL,
                        `category_id` integer NULL,
                        `created_by_id` bigint NULL,
                        `service_id` bigint NULL,
                        `staff_id` bigint NOT NULL,
                        CONSTRAINT `task_routing_rules_staff_id_fk`
                            FOREIGN KEY (`staff_id`) REFERENCES `staff_users` (`id`),
                        CONSTRAINT `task_routing_rules_created_by_id_fk`
                            FOREIGN KEY (`created_by_id`) REFERENCES `staff_users` (`id`),
                        CONSTRAINT `task_routing_rules_service_id_fk`
                            FOREIGN KEY (`service_id`) REFERENCES `services` (`id`),
                        CONSTRAINT `task_routing_rules_category_id_fk`
                            FOREIGN KEY (`category_id`) REFERENCES `service_categories` (`id`)
                    );
                    CREATE INDEX `task_routin_is_acti_be5a57_idx`
                        ON `task_routing_rules` (`is_active`, `auto_assign`, `priority`);
                    CREATE INDEX `task_routing_rules_express_mode_idx`
                        ON `task_routing_rules` (`express_mode`);
                    CREATE INDEX `task_routing_rules_is_active_idx`
                        ON `task_routing_rules` (`is_active`);
                    CREATE INDEX `task_routing_rules_staff_id_idx`
                        ON `task_routing_rules` (`staff_id`);
                    CREATE INDEX `task_routing_rules_service_id_idx`
                        ON `task_routing_rules` (`service_id`);
                    CREATE INDEX `task_routing_rules_category_id_idx`
                        ON `task_routing_rules` (`category_id`);
                    CREATE INDEX `task_routing_rules_created_by_id_idx`
                        ON `task_routing_rules` (`created_by_id`);
                    """,
                    reverse_sql="DROP TABLE IF EXISTS `task_routing_rules`;",
                ),
            ],
        ),
    ]
