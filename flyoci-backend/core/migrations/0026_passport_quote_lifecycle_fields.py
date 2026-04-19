from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0025_alter_application_quote_status"),
    ]

    operations = [
        migrations.AddField(
            model_name="application",
            name="quote_amount_pence",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="application",
            name="quote_expires_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="application",
            name="quote_notes",
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name="application",
            name="quote_set_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name="application",
            name="quote_status",
            field=models.CharField(
                choices=[
                    ("PENDING_QUOTE", "Pending Quote"),
                    ("QUOTED", "Quoted"),
                    ("QUOTE_ACCEPTED", "Quote Accepted"),
                    ("PAID", "Paid"),
                    ("EXPIRED", "Expired"),
                ],
                default="PENDING_QUOTE",
                max_length=20,
            ),
        ),
    ]
