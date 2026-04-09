from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0012_staff_auth_models"),
    ]

    operations = [
        migrations.CreateModel(
            name="StaffAuditLog",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("action", models.CharField(max_length=100)),
                ("target", models.CharField(blank=True, max_length=255)),
                ("ip_address", models.GenericIPAddressField(blank=True, null=True)),
                ("timestamp", models.DateTimeField(auto_now_add=True)),
                (
                    "staff_user",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="audit_logs",
                        to="core.staffuser",
                    ),
                ),
            ],
            options={
                "verbose_name_plural": "Staff Audit Logs",
                "db_table": "staff_audit_logs",
                "ordering": ["-timestamp"],
            },
        ),
    ]
