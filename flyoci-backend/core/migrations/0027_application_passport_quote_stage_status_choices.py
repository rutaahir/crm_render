from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0026_passport_quote_lifecycle_fields"),
    ]

    operations = [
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
                    ("paid", "Paid"),
                    ("completed", "Completed"),
                ],
                default="draft",
                max_length=50,
            ),
        ),
        migrations.AlterField(
            model_name="application",
            name="current_stage",
            field=models.CharField(
                choices=[
                    ("registered", "Registered"),
                    ("email_confirmed", "Email Confirmed"),
                    ("payment_pending", "Payment Pending"),
                    ("paid", "Payment Confirmed"),
                    ("audit_pending", "Audit Pending"),
                    ("docs_received", "Documents Received"),
                    ("initial_review", "Initial Review"),
                    ("in_preparation", "In Preparation"),
                    ("submitted", "Submitted"),
                    ("decision_received", "Decision Received"),
                    ("closed", "Closed"),
                    ("correction_requested", "Correction Requested"),
                ],
                default="registered",
                max_length=40,
            ),
        ),
    ]
