# Generated manually for Apostille extended flow

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0030_alter_service_service_type"),
    ]

    operations = [
        migrations.AddField(
            model_name="application",
            name="quote_currency",
            field=models.CharField(blank=True, default="GBP", max_length=3),
        ),
        migrations.AddField(
            model_name="application",
            name="review_note",
            field=models.TextField(blank=True, help_text="Customer-visible review note for Apostille/public tracking"),
        ),
        migrations.AddField(
            model_name="application",
            name="internal_admin_notes",
            field=models.TextField(blank=True, help_text="Internal admin notes (not exposed on public track)"),
        ),
        migrations.AddField(
            model_name="application",
            name="delivery_name",
            field=models.CharField(blank=True, max_length=255),
        ),
        migrations.AddField(
            model_name="application",
            name="delivery_address_line1",
            field=models.CharField(blank=True, max_length=255),
        ),
        migrations.AddField(
            model_name="application",
            name="delivery_address_line2",
            field=models.CharField(blank=True, max_length=255),
        ),
        migrations.AddField(
            model_name="application",
            name="delivery_city",
            field=models.CharField(blank=True, max_length=120),
        ),
        migrations.AddField(
            model_name="application",
            name="delivery_postcode",
            field=models.CharField(blank=True, max_length=30),
        ),
        migrations.AddField(
            model_name="application",
            name="delivery_country",
            field=models.CharField(blank=True, max_length=120),
        ),
        migrations.AddField(
            model_name="application",
            name="delivery_special_instructions",
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name="application",
            name="final_submission_completed",
            field=models.BooleanField(default=False),
        ),
        migrations.AlterField(
            model_name="application",
            name="application_status",
            field=models.CharField(
                choices=[
                    ("draft", "Draft"),
                    ("audit_pending", "Audit Pending"),
                    ("pending_quote", "Pending Quote"),
                    ("quoted", "Quoted"),
                    ("submitted", "Submitted"),
                    ("under_review", "Under Review"),
                    ("correction_requested", "Correction Requested"),
                    ("reuploaded_pending_review", "Reuploaded Pending Review"),
                    ("approved", "Approved"),
                    ("rejected", "Rejected"),
                    ("payment_pending", "Payment Pending"),
                    ("payment_received", "Payment Received"),
                    ("final_submission_pending", "Final Submission Pending"),
                    ("processing", "Processing"),
                    ("paid", "Paid"),
                    ("completed", "Completed"),
                    ("dispatched", "Dispatched"),
                ],
                default="draft",
                max_length=50,
            ),
        ),
    ]
