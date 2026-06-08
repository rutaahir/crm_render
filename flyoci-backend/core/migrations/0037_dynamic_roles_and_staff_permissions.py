from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0036_role_permissions_notification_prefs"),
    ]

    operations = [
        migrations.CreateModel(
            name="ConsoleRoleDefinition",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("slug", models.SlugField(max_length=50, unique=True)),
                ("label", models.CharField(max_length=120)),
                ("description", models.TextField(blank=True)),
                ("is_system", models.BooleanField(default=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name_plural": "Console Role Definitions",
                "db_table": "console_role_definitions",
                "ordering": ["label"],
            },
        ),
        migrations.CreateModel(
            name="ConsolePermissionModule",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("key", models.SlugField(max_length=50, unique=True)),
                ("label", models.CharField(max_length=120)),
                ("is_active", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name_plural": "Console Permission Modules",
                "db_table": "console_permission_modules",
                "ordering": ["label"],
            },
        ),
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name="StaffModulePermission",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("module_key", models.CharField(max_length=50)),
                        ("allowed", models.BooleanField(default=False)),
                        ("updated_at", models.DateTimeField(auto_now=True)),
                        (
                            "staff_user",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="module_permissions",
                                to="core.staffuser",
                                db_constraint=False,
                            ),
                        ),
                    ],
                    options={
                        "verbose_name_plural": "Staff Module Permissions",
                        "db_table": "staff_module_permissions",
                        "unique_together": {("staff_user", "module_key")},
                        "indexes": [models.Index(fields=["staff_user", "module_key"], name="staff_mod_perm_staff_key_idx")],
                    },
                ),
            ],
            database_operations=[
                migrations.RunSQL(
                    sql="""
                        CREATE TABLE IF NOT EXISTS staff_module_permissions (
                            id BIGINT AUTO_INCREMENT NOT NULL PRIMARY KEY,
                            module_key VARCHAR(50) NOT NULL,
                            allowed TINYINT(1) NOT NULL,
                            updated_at DATETIME(6) NOT NULL,
                            staff_user_id INT NOT NULL,
                            UNIQUE KEY staff_module_permissions_staff_user_id_module_key_uniq (staff_user_id, module_key),
                            KEY staff_mod_perm_staff_key_idx (staff_user_id, module_key),
                            CONSTRAINT staff_mod_perm_staff_user_fk
                                FOREIGN KEY (staff_user_id) REFERENCES staff_users (id)
                        );
                    """,
                    reverse_sql="DROP TABLE IF EXISTS staff_module_permissions;",
                ),
            ],
        ),
    ]
