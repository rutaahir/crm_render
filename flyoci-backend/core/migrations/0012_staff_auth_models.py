from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0011_application_audit_skip_fields"),
    ]

    operations = [
        migrations.CreateModel(
            name="StaffUser",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("full_name", models.CharField(max_length=255)),
                ("email", models.EmailField(max_length=254, unique=True)),
                ("phone", models.CharField(blank=True, max_length=20)),
                ("password", models.CharField(max_length=255)),
                (
                    "role",
                    models.CharField(
                        choices=[
                            ("admin", "Admin"),
                            ("ops_manager", "Operations Manager"),
                            ("audit_officer", "Audit Officer"),
                            ("case_worker", "Case Worker"),
                            ("viewer", "Viewer"),
                        ],
                        max_length=30,
                    ),
                ),
                ("is_active", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("last_login", models.DateTimeField(blank=True, null=True)),
                ("last_login_ip", models.GenericIPAddressField(blank=True, null=True)),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="created_staff_users",
                        to="core.staffuser",
                    ),
                ),
            ],
            options={
                "verbose_name_plural": "Staff Users",
                "db_table": "staff_users",
                "ordering": ["-created_at"],
            },
        ),
        migrations.CreateModel(
            name="StaffLoginAttempt",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("email", models.EmailField(max_length=254)),
                ("ip_address", models.GenericIPAddressField(blank=True, null=True)),
                ("success", models.BooleanField(default=False)),
                ("timestamp", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "verbose_name_plural": "Staff Login Attempts",
                "db_table": "staff_login_attempts",
                "ordering": ["-timestamp"],
            },
        ),
        migrations.CreateModel(
            name="StaffLoginOTP",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("otp_code", models.CharField(max_length=6)),
                ("expires_at", models.DateTimeField()),
                ("is_used", models.BooleanField(default=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "staff_user",
                    models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="login_otps", to="core.staffuser"),
                ),
            ],
            options={
                "verbose_name_plural": "Staff Login OTPs",
                "db_table": "staff_login_otps",
                "ordering": ["-created_at"],
            },
        ),
    ]
