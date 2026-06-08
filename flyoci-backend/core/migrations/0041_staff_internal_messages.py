from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0040_console_notification_modules"),
    ]

    operations = [
        migrations.CreateModel(
            name="StaffInternalMessage",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("message_text", models.TextField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "application",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="staff_internal_messages",
                        to="core.application",
                    ),
                ),
                (
                    "recipient",
                    models.ForeignKey(
                        blank=True,
                        db_constraint=False,
                        help_text="Null = visible to all console staff",
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="received_staff_internal_messages",
                        to="core.staffuser",
                    ),
                ),
                (
                    "sender",
                    models.ForeignKey(
                        blank=True,
                        db_constraint=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="sent_staff_internal_messages",
                        to="core.staffuser",
                    ),
                ),
            ],
            options={
                "verbose_name_plural": "Staff Internal Messages",
                "db_table": "staff_internal_messages",
                "ordering": ["-created_at"],
            },
        ),
    ]
