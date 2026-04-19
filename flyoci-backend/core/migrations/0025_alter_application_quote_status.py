from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0024_application_quote_fields"),
    ]

    operations = [
        migrations.AlterField(
            model_name="application",
            name="quote_status",
            field=models.CharField(
                choices=[
                    ("PENDING_QUOTE", "Pending Quote"),
                    ("QUOTED", "Quoted"),
                    ("QUOTE_ACCEPTED", "Quote Accepted"),
                    ("PAID", "Paid"),
                ],
                default="PENDING_QUOTE",
                max_length=20,
            ),
        ),
    ]
