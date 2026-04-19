from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0020_remove_correctionmessage_application_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="staffuser",
            name="last_activity",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="staffuser",
            name="failed_login_attempts",
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="staffuser",
            name="is_locked",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="staffuser",
            name="locked_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="staffloginotp",
            name="action_type",
            field=models.CharField(choices=[("LOGIN", "Login"), ("SENSITIVE_ACTION", "Sensitive Action")], default="LOGIN", max_length=20),
        ),
    ]
