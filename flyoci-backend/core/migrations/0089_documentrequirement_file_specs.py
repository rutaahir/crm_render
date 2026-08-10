from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0088_alter_application_audit_fee_pence"),
    ]

    operations = [
        migrations.AddField(
            model_name="documentrequirement",
            name="allowed_file_types",
            field=models.JSONField(
                blank=True,
                default=list,
                help_text='Allowed extensions, e.g. ["pdf","jpg","png"]. Empty = PDF/JPG/PNG default.',
            ),
        ),
        migrations.AddField(
            model_name="documentrequirement",
            name="max_file_size_mb",
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                help_text="Max upload size in MB. Blank = no max-size check on the client.",
                max_digits=6,
                null=True,
            ),
        ),
    ]
