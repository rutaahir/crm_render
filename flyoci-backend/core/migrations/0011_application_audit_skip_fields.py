from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0010_application_amount_due_pence_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="application",
            name="audit_skipped",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="application",
            name="audit_skip_disclaimer_accepted",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="application",
            name="audit_skipped_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
