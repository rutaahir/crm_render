from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0086_documentdeletionrequest_last_staff_notified_at"),
    ]

    operations = [
        migrations.AddField(
            model_name="easyflybooking",
            name="from_airport",
            field=models.CharField(
                blank=True,
                default="",
                help_text="Origin airport IATA code.",
                max_length=10,
            ),
        ),
        migrations.AddField(
            model_name="easyflybooking",
            name="to_airport",
            field=models.CharField(
                blank=True,
                default="",
                help_text="Destination airport IATA code.",
                max_length=10,
            ),
        ),
    ]
