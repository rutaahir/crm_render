from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0034_easyflybooking_files_and_payment"),
    ]

    operations = [
        migrations.AddField(
            model_name="easyflybooking",
            name="attachment_name_tokens",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]