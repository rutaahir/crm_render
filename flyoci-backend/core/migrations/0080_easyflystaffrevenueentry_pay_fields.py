from decimal import Decimal

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0079_application_created_by"),
    ]

    operations = [
        migrations.AddField(
            model_name="easyflystaffrevenueentry",
            name="pay_agreed",
            field=models.DecimalField(decimal_places=2, default=Decimal("0"), max_digits=10),
        ),
        migrations.AddField(
            model_name="easyflystaffrevenueentry",
            name="govt_fees",
            field=models.DecimalField(decimal_places=2, default=Decimal("0"), max_digits=10),
        ),
    ]
