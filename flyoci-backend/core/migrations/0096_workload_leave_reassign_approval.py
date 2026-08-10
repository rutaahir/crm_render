# Generated for leave-reassign approval settings.
# NOTE: staff_users.id / tasks.id are BIGINT in this database, while
# DEFAULT_AUTO_FIELD is AutoField — plain CreateModel FKs emit INT and fail on MySQL.

from django.db import migrations, models
import django.db.models.deletion


CREATE_SQL = """
CREATE TABLE IF NOT EXISTS `workload_settings` (
  `id` bigint NOT NULL AUTO_INCREMENT,
  `require_admin_approval_on_leave_reassign` tinyint(1) NOT NULL,
  `updated_at` datetime(6) NOT NULL,
  `updated_by_id` bigint DEFAULT NULL,
  PRIMARY KEY (`id`),
  CONSTRAINT `workload_settings_updated_by_id_fk`
    FOREIGN KEY (`updated_by_id`) REFERENCES `staff_users` (`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `task_reassign_requests` (
  `id` bigint NOT NULL AUTO_INCREMENT,
  `status` varchar(20) NOT NULL,
  `note` longtext NOT NULL,
  `review_note` longtext NOT NULL,
  `reviewed_at` datetime(6) DEFAULT NULL,
  `created_at` datetime(6) NOT NULL,
  `updated_at` datetime(6) NOT NULL,
  `from_staff_id` bigint NOT NULL,
  `requested_by_id` bigint NOT NULL,
  `reviewed_by_id` bigint DEFAULT NULL,
  `task_id` bigint NOT NULL,
  `to_staff_id` bigint NOT NULL,
  PRIMARY KEY (`id`),
  KEY `task_reasig_status_crt_idx` (`status`, `created_at`),
  KEY `task_reasig_task_status_idx` (`task_id`, `status`),
  CONSTRAINT `task_reassign_from_staff_id_fk`
    FOREIGN KEY (`from_staff_id`) REFERENCES `staff_users` (`id`) ON DELETE CASCADE,
  CONSTRAINT `task_reassign_to_staff_id_fk`
    FOREIGN KEY (`to_staff_id`) REFERENCES `staff_users` (`id`) ON DELETE CASCADE,
  CONSTRAINT `task_reassign_requested_by_id_fk`
    FOREIGN KEY (`requested_by_id`) REFERENCES `staff_users` (`id`) ON DELETE CASCADE,
  CONSTRAINT `task_reassign_reviewed_by_id_fk`
    FOREIGN KEY (`reviewed_by_id`) REFERENCES `staff_users` (`id`) ON DELETE SET NULL,
  CONSTRAINT `task_reassign_task_id_fk`
    FOREIGN KEY (`task_id`) REFERENCES `tasks` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
"""

DROP_SQL = """
DROP TABLE IF EXISTS `task_reassign_requests`;
DROP TABLE IF EXISTS `workload_settings`;
"""


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0095_adminalert_staff_leave_express"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunSQL(CREATE_SQL, reverse_sql=DROP_SQL),
            ],
            state_operations=[
                migrations.CreateModel(
                    name="WorkloadSettings",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        (
                            "require_admin_approval_on_leave_reassign",
                            models.BooleanField(
                                default=False,
                                help_text="If enabled, staff on leave need admin approval to reassign tasks to colleagues.",
                            ),
                        ),
                        ("updated_at", models.DateTimeField(auto_now=True)),
                        (
                            "updated_by",
                            models.ForeignKey(
                                blank=True,
                                null=True,
                                on_delete=django.db.models.deletion.SET_NULL,
                                related_name="workload_settings_updates",
                                to="core.staffuser",
                            ),
                        ),
                    ],
                    options={
                        "verbose_name_plural": "Workload Settings",
                        "db_table": "workload_settings",
                    },
                ),
                migrations.CreateModel(
                    name="TaskReassignRequest",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        (
                            "status",
                            models.CharField(
                                choices=[
                                    ("pending", "Pending"),
                                    ("approved", "Approved"),
                                    ("rejected", "Rejected"),
                                    ("cancelled", "Cancelled"),
                                ],
                                db_index=True,
                                default="pending",
                                max_length=20,
                            ),
                        ),
                        ("note", models.TextField(blank=True, default="")),
                        ("review_note", models.TextField(blank=True, default="")),
                        ("reviewed_at", models.DateTimeField(blank=True, null=True)),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        ("updated_at", models.DateTimeField(auto_now=True)),
                        (
                            "from_staff",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="reassign_requests_from",
                                to="core.staffuser",
                            ),
                        ),
                        (
                            "requested_by",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="reassign_requests_created",
                                to="core.staffuser",
                            ),
                        ),
                        (
                            "reviewed_by",
                            models.ForeignKey(
                                blank=True,
                                null=True,
                                on_delete=django.db.models.deletion.SET_NULL,
                                related_name="reassign_requests_reviewed",
                                to="core.staffuser",
                            ),
                        ),
                        (
                            "task",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="reassign_requests",
                                to="core.task",
                            ),
                        ),
                        (
                            "to_staff",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="reassign_requests_to",
                                to="core.staffuser",
                            ),
                        ),
                    ],
                    options={
                        "db_table": "task_reassign_requests",
                        "ordering": ["-created_at"],
                    },
                ),
                migrations.AddIndex(
                    model_name="taskreassignrequest",
                    index=models.Index(fields=["status", "created_at"], name="task_reasig_status_crt_idx"),
                ),
                migrations.AddIndex(
                    model_name="taskreassignrequest",
                    index=models.Index(fields=["task", "status"], name="task_reasig_task_status_idx"),
                ),
            ],
        ),
    ]
