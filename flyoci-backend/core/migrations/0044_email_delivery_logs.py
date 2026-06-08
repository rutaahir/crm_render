from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0043_alter_blockedipaddress_id_and_more"),
    ]

    operations = [
        migrations.CreateModel(
            name="EmailDeliveryLog",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("recipient_email", models.EmailField(max_length=254)),
                (
                    "recipient_type",
                    models.CharField(
                        choices=[("staff", "Staff"), ("user", "Customer/User"), ("other", "Other")],
                        default="other",
                        max_length=20,
                    ),
                ),
                ("subject", models.CharField(max_length=255)),
                (
                    "status",
                    models.CharField(
                        choices=[("sent", "Sent"), ("failed", "Failed")],
                        default="sent",
                        max_length=20,
                    ),
                ),
                ("error_message", models.TextField(blank=True)),
                ("context_label", models.CharField(blank=True, max_length=120)),
                ("application_reference", models.CharField(blank=True, max_length=64)),
                ("triggered_by", models.CharField(blank=True, max_length=100)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "verbose_name_plural": "Email Delivery Logs",
                "db_table": "email_delivery_logs",
                "ordering": ["-created_at"],
                "indexes": [
                    models.Index(fields=["recipient_type", "status"], name="email_deliv_recipie_idx"),
                    models.Index(fields=["created_at"], name="email_deliv_created_idx"),
                ],
            },
        ),
    ]
