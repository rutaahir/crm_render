from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0039_rename_staff_mod_perm_staff_key_idx_staff_modul_staff_u_ea37da_idx_and_more"),
    ]

    operations = [
        migrations.CreateModel(
            name="ConsoleNotificationModule",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("key", models.SlugField(max_length=50, unique=True)),
                ("label", models.CharField(max_length=120)),
                ("description", models.TextField(blank=True)),
                ("is_active", models.BooleanField(default=True)),
                ("is_system", models.BooleanField(default=False)),
                ("admin_default_enabled", models.BooleanField(default=True)),
                ("alert_types", models.JSONField(blank=True, default=list)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name_plural": "Console Notification Modules",
                "db_table": "console_notification_modules",
                "ordering": ["label"],
            },
        ),
    ]
