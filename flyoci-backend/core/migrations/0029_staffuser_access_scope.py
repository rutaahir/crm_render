from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0028_task_assigned_staff_alter_adminalert_alert_type"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunSQL(
                    sql="""
                        SET @col_exists := (
                            SELECT COUNT(*)
                            FROM information_schema.COLUMNS
                            WHERE TABLE_SCHEMA = DATABASE()
                              AND TABLE_NAME = 'staff_users'
                              AND COLUMN_NAME = 'access_scope'
                        );
                        SET @ddl := IF(
                            @col_exists = 0,
                            'ALTER TABLE `staff_users` ADD COLUMN `access_scope` varchar(20) NOT NULL DEFAULT ''all''',
                            'SELECT 1'
                        );
                        PREPARE stmt FROM @ddl;
                        EXECUTE stmt;
                        DEALLOCATE PREPARE stmt;
                    """,
                    reverse_sql="ALTER TABLE `staff_users` DROP COLUMN `access_scope`;",
                )
            ],
            state_operations=[
                migrations.AddField(
                    model_name="staffuser",
                    name="access_scope",
                    field=models.CharField(
                        choices=[
                            ("all", "All Access"),
                            ("easyfly_only", "EasyFly Only"),
                            ("exclude_easyfly", "Exclude EasyFly"),
                        ],
                        default="all",
                        max_length=20,
                    ),
                ),
            ],
        ),
    ]
