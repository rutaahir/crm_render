from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0008_alter_activitylog_id_alter_application_id_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='user',
            name='evisa_registration_snapshot',
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
