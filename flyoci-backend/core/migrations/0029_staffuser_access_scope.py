from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0028_task_assigned_staff_alter_adminalert_alert_type"),
    ]

    operations = [
        migrations.AddField(
            model_name="staffuser",
            name="access_scope",
            field=models.CharField(
                choices=[
                    ("all", "All Access"),
                    ("easyfly_only", "EasyFly Only"),
                    ("exclude_easyfly", "Exclude EasyFly"),
                ],
                default="all",
                max_length=20,
            ),
        ),
    ]
