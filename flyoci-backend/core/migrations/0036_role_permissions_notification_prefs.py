from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0035_easyflybooking_attachment_name_tokens"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name="RoleModulePermission",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        (
                            "role",
                            models.CharField(
                                choices=[
                                    ("admin", "Admin"),
                                    ("ops_manager", "Operations Manager"),
                                    ("case_processor", "Case Processor"),
                                    ("reviewer", "Reviewer"),
                                    ("support_agent", "Support Agent"),
                                ],
                                max_length=30,
                            ),
                        ),
                        ("module_key", models.CharField(max_length=50)),
                        ("allowed", models.BooleanField(default=False)),
                        ("updated_at", models.DateTimeField(auto_now=True)),
                    ],
                    options={
                        "verbose_name_plural": "Role Module Permissions",
                        "db_table": "role_module_permissions",
                        "unique_together": {("role", "module_key")},
                        "indexes": [models.Index(fields=["role", "module_key"], name="role_mod_perm_role_key_idx")],
                    },
                ),
                migrations.CreateModel(
                    name="StaffNotificationPreference",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("modules", models.JSONField(blank=True, default=dict)),
                        ("updated_at", models.DateTimeField(auto_now=True)),
                        (
                            "staff_user",
                            models.OneToOneField(
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="notification_preferences",
                                to="core.staffuser",
                                db_constraint=False,
                            ),
                        ),
                    ],
                    options={
                        "verbose_name_plural": "Staff Notification Preferences",
                        "db_table": "staff_notification_preferences",
                    },
                ),
            ],
            database_operations=[
                migrations.RunSQL(
                    sql="""
                        CREATE TABLE IF NOT EXISTS role_module_permissions (
                            id BIGINT AUTO_INCREMENT NOT NULL PRIMARY KEY,
                            role VARCHAR(30) NOT NULL,
                            module_key VARCHAR(50) NOT NULL,
                            allowed TINYINT(1) NOT NULL,
                            updated_at DATETIME(6) NOT NULL,
                            UNIQUE KEY role_module_permissions_role_module_key_uniq (role, module_key),
                            KEY role_mod_perm_role_key_idx (role, module_key)
                        );
                        CREATE TABLE IF NOT EXISTS staff_notification_preferences (
                            id BIGINT AUTO_INCREMENT NOT NULL PRIMARY KEY,
                            modules JSON NOT NULL,
                            updated_at DATETIME(6) NOT NULL,
                            staff_user_id INT NOT NULL UNIQUE,
                            CONSTRAINT staff_notif_pref_staff_user_fk
                                FOREIGN KEY (staff_user_id) REFERENCES staff_users (id)
                        );
                    """,
                    reverse_sql="""
                        DROP TABLE IF EXISTS staff_notification_preferences;
                        DROP TABLE IF EXISTS role_module_permissions;
                    """,
                ),
            ],
        ),
    ]
