from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0033_easyflybooking'),
    ]

    operations = [
        migrations.AddField(
            model_name='easyflybooking',
            name='invoice_file',
            field=models.FileField(blank=True, null=True, upload_to='easyfly/docs/invoice/'),
        ),
        migrations.AddField(
            model_name='easyflybooking',
            name='atol_file',
            field=models.FileField(blank=True, null=True, upload_to='easyfly/docs/atol/'),
        ),
        migrations.AddField(
            model_name='easyflybooking',
            name='passport_file',
            field=models.FileField(blank=True, null=True, upload_to='easyfly/docs/passport/'),
        ),
        migrations.AddField(
            model_name='easyflybooking',
            name='age_screenshot_file',
            field=models.FileField(blank=True, null=True, upload_to='easyfly/docs/age/'),
        ),
        migrations.AddField(
            model_name='easyflybooking',
            name='payment_screenshot_file',
            field=models.FileField(blank=True, null=True, upload_to='easyfly/payment/screenshots/'),
        ),
        migrations.AddField(
            model_name='easyflybooking',
            name='receipt_file',
            field=models.FileField(blank=True, null=True, upload_to='easyfly/payment/receipts/'),
        ),
        migrations.AddField(
            model_name='easyflybooking',
            name='transfer_screenshot_file',
            field=models.FileField(blank=True, null=True, upload_to='easyfly/payment/transfer/'),
        ),
        migrations.AddField(
            model_name='easyflybooking',
            name='razorpay_order_id',
            field=models.CharField(blank=True, max_length=255),
        ),
        migrations.AddField(
            model_name='easyflybooking',
            name='razorpay_payment_id',
            field=models.CharField(blank=True, max_length=255),
        ),
        migrations.AddField(
            model_name='easyflybooking',
            name='razorpay_signature',
            field=models.CharField(blank=True, max_length=255),
        ),
        migrations.AddField(
            model_name='easyflybooking',
            name='payment_status',
            field=models.CharField(choices=[('pending', 'Pending'), ('created', 'Created'), ('paid', 'Paid'), ('failed', 'Failed')], default='pending', max_length=20),
        ),
    ]