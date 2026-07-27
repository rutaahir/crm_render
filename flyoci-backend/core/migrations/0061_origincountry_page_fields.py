from django.db import migrations, models
from django.utils.text import slugify


SEED = {
    "USA": {
        "slug": "american-citizens",
        "page_title": "Indian Visa for American Citizens",
        "page_subtitle": (
            "Our visa experts handle your India e-Visa application with clear guidance, "
            "document checks, and updates — for US applicants travelling to India."
        ),
        "faqs": [
            {
                "question": "Can US citizens get an e-Visa for India?",
                "answer": (
                    "Yes. US citizens can apply for Indian tourist e-Visas for tourism and "
                    "short visits. FlyOCI helps you prepare and submit a complete application."
                ),
            },
            {
                "question": "What documents do American tourists usually need?",
                "answer": (
                    "A passport with at least six months’ validity, a clear bio-page scan, "
                    "and a recent digital photo that meets Indian e-Visa specifications."
                ),
            },
            {
                "question": "How long can I stay in India on a tourist e-Visa?",
                "answer": (
                    "Stay limits depend on the visa type you choose (for example 30-day or "
                    "longer-validity tourist e-Visas). We show the options and rules for your case."
                ),
            },
        ],
    },
    "UK": {
        "slug": "british-citizens",
        "page_title": "Indian Visa for British Citizens",
        "page_subtitle": (
            "Apply for an Indian e-Visa from the UK with FlyOCI — structured checks so your "
            "application moves forward the first time."
        ),
        "faqs": [
            {
                "question": "Can UK citizens apply for an Indian e-Visa online?",
                "answer": (
                    "Yes. British passport holders can apply for Indian tourist e-Visas online. "
                    "FlyOCI guides document preparation and submission steps."
                ),
            },
            {
                "question": "Do I need to visit VFS for an e-Visa?",
                "answer": (
                    "Indian tourist e-Visas are typically completed online. FlyOCI is an "
                    "independent private service and is not affiliated with VFS or the government."
                ),
            },
        ],
    },
    "CA": {
        "slug": "canadian-citizens",
        "page_title": "Indian Visa for Canadian Citizens",
        "page_subtitle": "Expert-backed Indian e-Visa support for applicants applying from Canada.",
        "faqs": [],
    },
    "UAE": {
        "slug": "uae-citizens",
        "page_title": "Indian Visa for UAE Citizens",
        "page_subtitle": "Clear Indian e-Visa guidance for applicants applying from the UAE.",
        "faqs": [],
    },
    "MY": {
        "slug": "malaysian-citizens",
        "page_title": "Indian Visa for Malaysian Citizens",
        "page_subtitle": "Indian e-Visa support for Malaysian citizens travelling to India.",
        "faqs": [],
    },
    "AU": {
        "slug": "australian-citizens",
        "page_title": "Indian Visa for Australian Citizens",
        "page_subtitle": "Indian e-Visa support for Australian citizens travelling to India.",
        "faqs": [],
    },
    "DE": {
        "slug": "german-citizens",
        "page_title": "Indian Visa for German Citizens",
        "page_subtitle": "Indian e-Visa support for German citizens travelling to India.",
        "faqs": [],
    },
    "SL": {
        "slug": "sri-lankan-citizens",
        "page_title": "Indian Visa for Sri Lankan Citizens",
        "page_subtitle": "Indian e-Visa support for Sri Lankan citizens travelling to India.",
        "faqs": [],
    },
}


def seed_page_fields(apps, schema_editor):
    OriginCountry = apps.get_model("core", "OriginCountry")
    used = set()
    for row in OriginCountry.objects.all().order_by("id"):
        seed = SEED.get(row.country_code, {})
        slug = (seed.get("slug") or slugify(row.name) or f"country-{row.id}").strip()
        base = slug
        i = 2
        while slug in used or OriginCountry.objects.filter(slug=slug).exclude(id=row.id).exists():
            slug = f"{base}-{i}"
            i += 1
        used.add(slug)
        row.slug = slug
        if not (row.page_title or "").strip():
            row.page_title = seed.get("page_title") or f"Indian Visa for {row.name}"
        if not (row.page_subtitle or "").strip():
            row.page_subtitle = seed.get("page_subtitle") or (
                f"Apply for an Indian e-Visa from {row.name} with FlyOCI expert support."
            )
        if not row.faqs:
            row.faqs = seed.get("faqs") or []
        row.save(update_fields=["slug", "page_title", "page_subtitle", "faqs", "updated_at"])


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0060_alter_origincountry_id"),
    ]

    operations = [
        migrations.AddField(
            model_name="origincountry",
            name="slug",
            field=models.SlugField(
                blank=True,
                db_index=True,
                default="",
                help_text="Public page path segment, e.g. american-citizens → /visa/india/american-citizens",
                max_length=160,
            ),
        ),
        migrations.AddField(
            model_name="origincountry",
            name="page_title",
            field=models.CharField(
                blank=True,
                help_text="Country landing hero title, e.g. Indian Visa for American Citizens.",
                max_length=255,
            ),
        ),
        migrations.AddField(
            model_name="origincountry",
            name="page_subtitle",
            field=models.TextField(blank=True, help_text="Country landing hero supporting copy."),
        ),
        migrations.AddField(
            model_name="origincountry",
            name="faqs",
            field=models.JSONField(
                blank=True,
                default=list,
                help_text='[{"question": "...", "answer": "..."}]',
            ),
        ),
        migrations.RunPython(seed_page_fields, noop_reverse),
        migrations.AlterField(
            model_name="origincountry",
            name="slug",
            field=models.SlugField(
                blank=True,
                db_index=True,
                default="",
                help_text="Public page path segment, e.g. american-citizens → /visa/india/american-citizens",
                max_length=160,
                unique=True,
            ),
        ),
    ]
