from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0078_rename_document_de_status_req_idx_document_de_status_1dc6c5_idx_and_more"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.AddField(
                    model_name="application",
                    name="created_by",
                    field=models.ForeignKey(
                        blank=True,
                        help_text="Customer who started the order when the application belongs to a verified co-applicant email.",
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="created_applications",
                        to="core.user",
                    ),
                ),
            ],
            database_operations=[
                # users.id is BIGINT in MySQL while Django AutoField would emit INT — force BIGINT.
                migrations.RunSQL(
                    sql=[
                        "ALTER TABLE `applications` ADD COLUMN `created_by_id` bigint NULL",
                        "ALTER TABLE `applications` ADD CONSTRAINT `applications_created_by_id_fk` "
                        "FOREIGN KEY (`created_by_id`) REFERENCES `users` (`id`)",
                        "CREATE INDEX `applications_created_by_id_idx` ON `applications` (`created_by_id`)",
                    ],
                    reverse_sql=[
                        "ALTER TABLE `applications` DROP FOREIGN KEY `applications_created_by_id_fk`",
                        "DROP INDEX `applications_created_by_id_idx` ON `applications`",
                        "ALTER TABLE `applications` DROP COLUMN `created_by_id`",
                    ],
                ),
            ],
        ),
    ]
