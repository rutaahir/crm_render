# Generated manually for staff_leave_express alert type

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0094_taskroutingrule"),
    ]

    operations = [
        migrations.AlterField(
            model_name="adminalert",
            name="alert_type",
            field=models.CharField(
                choices=[
                    ("sla_breach", "SLA Breach"),
                    ("payment_pending", "Payment Pending"),
                    ("security", "Security"),
                    ("security_breach", "Security Breach"),
                    ("correction", "Correction"),
                    ("follow_up_required", "Follow Up Required"),
                    ("lead_converted", "Lead Converted"),
                    ("staff_idle", "Staff Idle"),
                    ("staff_leave_express", "Staff Leave With Express Tickets"),
                    ("form_review_pending", "Form Review Pending"),
                    ("submission_ready", "Submission Ready"),
                    ("system", "System"),
                ],
                default="system",
                max_length=30,
            ),
        ),
    ]
