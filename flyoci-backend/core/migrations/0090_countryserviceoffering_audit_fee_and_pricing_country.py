from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0089_documentrequirement_file_specs"),
    ]

    operations = [
        migrations.AddField(
            model_name="countryserviceoffering",
            name="audit_fee",
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                help_text="Country override for assessment fee. Blank = use Service.audit_fee.",
                max_digits=10,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="application",
            name="pricing_country_slug",
            field=models.CharField(
                blank=True,
                db_index=True,
                default="",
                help_text="Selected pricing country slug (hub Country.slug). Empty = base Service fees.",
                max_length=64,
            ),
        ),
    ]
