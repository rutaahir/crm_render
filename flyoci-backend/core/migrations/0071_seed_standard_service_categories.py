"""Normalize catalog categories to the five public groupings.

Ensures:
  OCI, Indian Passport, Indian Visa, Apostille, Others

Keeps existing slugs (oci / passport / evisa / apostille / other) so code maps
and public pricing stay stable. Deactivates extra/legacy category rows.
"""

from django.db import migrations


CATEGORY_SEED = [
    ("oci", "OCI", 10),
    ("passport", "Indian Passport", 20),
    ("evisa", "Indian Visa", 30),
    ("apostille", "Apostille", 40),
    ("other", "Others", 50),
]

KEEP_SLUGS = {slug for slug, _name, _order in CATEGORY_SEED}


def forwards(apps, schema_editor):
    Category = apps.get_model("core", "Category")

    for slug, name, order in CATEGORY_SEED:
        row, created = Category.objects.get_or_create(
            slug=slug,
            defaults={
                "name": name,
                "display_order": order,
                "is_active": True,
            },
        )
        updates = []
        if row.name != name:
            row.name = name
            updates.append("name")
        if row.display_order != order:
            row.display_order = order
            updates.append("display_order")
        if not row.is_active:
            row.is_active = True
            updates.append("is_active")
        if updates:
            if hasattr(row, "updated_at"):
                updates.append("updated_at")
            row.save(update_fields=updates)

    # Hide legacy / ad-hoc categories from admin pickers without deleting FKs.
    Category.objects.exclude(slug__in=KEEP_SLUGS).filter(is_active=True).update(is_active=False)


def backwards(apps, schema_editor):
    Category = apps.get_model("core", "Category")
    legacy = [
        ("oci", "OCI", 10),
        ("evisa", "e-Visa", 20),
        ("passport", "Passport", 30),
        ("apostille", "Apostille", 40),
        ("other", "Other", 90),
    ]
    for slug, name, order in legacy:
        Category.objects.filter(slug=slug).update(
            name=name,
            display_order=order,
            is_active=True,
        )


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0070_fix_origin_country_image_urls"),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
