from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0067_seed_hub_country_offerings"),
    ]

    operations = [
        migrations.AddField(
            model_name="servicequestion",
            name="depends_on_code",
            field=models.CharField(
                blank=True,
                default="",
                help_text="Parent question code (e.g. country). When set, this question is shown after the parent is answered.",
                max_length=64,
            ),
        ),
        migrations.AddField(
            model_name="servicequestion",
            name="options_by_answer",
            field=models.JSONField(
                blank=True,
                default=dict,
                help_text='Cascading choices: map parent answer → list of options, e.g. {"United Kingdom": ["England", "Scotland"]}.',
            ),
        ),
    ]
