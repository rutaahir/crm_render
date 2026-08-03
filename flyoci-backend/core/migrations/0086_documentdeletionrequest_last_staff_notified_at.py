"""Track last staff notify time for pending admin action reminders."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0085_seed_apostille_document_requirements"),
    ]

    operations = [
        migrations.AddField(
            model_name="documentdeletionrequest",
            name="last_staff_notified_at",
            field=models.DateTimeField(blank=True, db_index=True, null=True),
        ),
    ]
