"""Mail credentials for admin-managed SMTP (support mailbox)."""

from django.db import migrations, models


def seed_support_mailbox(apps, schema_editor):
    MailCredential = apps.get_model("core", "MailCredential")
    if MailCredential.objects.exists():
        return
    MailCredential.objects.create(
        label="Support",
        email="support@flyoci.com",
        smtp_host="",
        smtp_port=None,
        password_encrypted="",
        routing_key="support",
        is_default=True,
        is_active=True,
    )


def unseed_support_mailbox(apps, schema_editor):
    MailCredential = apps.get_model("core", "MailCredential")
    MailCredential.objects.filter(email__iexact="support@flyoci.com", routing_key="support").delete()


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0075_homepage_settings_and_featured_services"),
    ]

    operations = [
        migrations.CreateModel(
            name="MailCredential",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("label", models.CharField(blank=True, default="", max_length=120)),
                ("email", models.EmailField(db_index=True, max_length=254)),
                (
                    "smtp_host",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Leave blank to use EMAIL_HOST from the server environment.",
                        max_length=255,
                    ),
                ),
                (
                    "smtp_port",
                    models.PositiveIntegerField(
                        blank=True,
                        help_text="Leave blank to use EMAIL_PORT. 465 = SSL, 587 = STARTTLS.",
                        null=True,
                    ),
                ),
                ("password_encrypted", models.TextField(blank=True, default="")),
                (
                    "routing_key",
                    models.CharField(
                        choices=[("support", "Support")],
                        db_index=True,
                        default="support",
                        max_length=40,
                    ),
                ),
                (
                    "is_default",
                    models.BooleanField(
                        db_index=True,
                        default=False,
                        help_text="Use for outgoing mail (default sender).",
                    ),
                ),
                ("is_active", models.BooleanField(db_index=True, default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name": "Mail credential",
                "verbose_name_plural": "Mail credentials",
                "db_table": "mail_credentials",
                "ordering": ["-is_default", "label", "email", "id"],
            },
        ),
        migrations.RunPython(seed_support_mailbox, unseed_support_mailbox),
    ]
