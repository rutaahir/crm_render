from django.db import migrations, models


def backfill_pay_agreed(apps, schema_editor):
    EasyFlyBooking = apps.get_model("core", "EasyFlyBooking")
    for booking in EasyFlyBooking.objects.all().iterator():
        paid = int(booking.amount_received or 0)
        due = int(booking.amount_due or 0)
        supplier = int(booking.amount_paid or 0)
        booking.pay_agreed = max(supplier, paid + due)
        booking.save(update_fields=["pay_agreed"])


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0080_easyflystaffrevenueentry_pay_fields"),
    ]

    operations = [
        migrations.AddField(
            model_name="easyflybooking",
            name="pay_agreed",
            field=models.PositiveIntegerField(
                default=0,
                help_text="Agreed total payable by the customer.",
            ),
        ),
        migrations.RunPython(backfill_pay_agreed, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="easyflybooking",
            name="amount_paid",
            field=models.PositiveIntegerField(
                default=0,
                help_text="Supplier fees / amount paid to supplier.",
            ),
        ),
        migrations.AlterField(
            model_name="easyflybooking",
            name="amount_received",
            field=models.PositiveIntegerField(
                default=0,
                help_text="Amount paid by the customer.",
            ),
        ),
    ]
