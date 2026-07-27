from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0054_category_and_feeplan"),
    ]

    operations = [
        migrations.AddField(
            model_name="easyflybooking",
            name="extra_amount",
            field=models.PositiveIntegerField(
                default=0,
                help_text="Any extra amount paid to supplier, customer, or other party.",
            ),
        ),
    ]
