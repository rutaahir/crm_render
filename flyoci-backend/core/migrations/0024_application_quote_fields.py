from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0023_merge_20260419_2043"),
    ]

    operations = [
        migrations.AddField(
            model_name="application",
            name="quoted_fee",
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=10, null=True),
        ),
        migrations.AddField(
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
