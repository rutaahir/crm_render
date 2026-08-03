from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0083_oci_questions_eoci_docs"),
    ]

    operations = [
        migrations.AlterField(
            model_name="application",
            name="audit_fee_pence",
            field=models.PositiveIntegerField(
                default=0,
                help_text="Early assessment fee in pence (Fresh OCI only; 0 = not offered).",
            ),
        ),
    ]
