from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0100_evisa_travel_questions_and_date_type"),
    ]

    operations = [
        migrations.AlterField(
            model_name="adminalert",
            name="severity",
            field=models.CharField(
                choices=[
                    ("super_critical", "Super Critical"),
                    ("critical", "Critical"),
                    ("high", "High"),
                    ("medium", "Medium"),
                    ("low", "Low"),
                ],
                default="medium",
                max_length=20,
            ),
        ),
    ]
