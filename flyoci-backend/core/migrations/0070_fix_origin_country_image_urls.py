"""Replace dead Unsplash thumbnails on homepage origin-country cards.

UK / Malaysia / Australia / Sri Lanka image_url values from 0059 now 404 on
images.unsplash.com, so cards render empty. Re-seed working URLs for all eight
defaults so fresh and existing environments stay in sync on migrate.
"""

from django.db import migrations


ORIGIN_COUNTRY_IMAGES = {
    "USA": "https://images.unsplash.com/photo-1485738422979-f5c462d49f74?auto=format&fit=crop&w=480&q=80",
    "UK": "https://images.unsplash.com/photo-1529655683826-aba9b3e77383?auto=format&fit=crop&w=480&q=80",
    "CA": "https://images.unsplash.com/photo-1517935706615-2717063c2225?auto=format&fit=crop&w=480&q=80",
    "UAE": "https://images.unsplash.com/photo-1512453979798-5ea266f8880c?auto=format&fit=crop&w=480&q=80",
    "MY": "https://images.unsplash.com/photo-1474181487882-5abf3f0ba6c2?auto=format&fit=crop&w=480&q=80",
    "AU": "https://images.unsplash.com/photo-1624138784614-87fd1b6528f8?auto=format&fit=crop&w=480&q=80",
    "DE": "https://images.unsplash.com/photo-1467269204594-9661b134dd2b?auto=format&fit=crop&w=480&q=80",
    "SL": "https://images.unsplash.com/photo-1566296314736-6eaac1ca0cb9?auto=format&fit=crop&w=480&q=80",
}


def forwards(apps, schema_editor):
    OriginCountry = apps.get_model("core", "OriginCountry")
    for code, image_url in ORIGIN_COUNTRY_IMAGES.items():
        OriginCountry.objects.filter(country_code=code).update(image_url=image_url)


def backwards(apps, schema_editor):
    # Previous (partially broken) seed URLs from 0059.
    OriginCountry = apps.get_model("core", "OriginCountry")
    legacy = {
        "USA": "https://images.unsplash.com/photo-1485738422979-f5c462d49f74?auto=format&fit=crop&w=480&q=80",
        "UK": "https://images.unsplash.com/photo-1513635269975-59663e0ac1bd?auto=format&fit=crop&w=480&q=80",
        "CA": "https://images.unsplash.com/photo-1517935706615-2717063c2225?auto=format&fit=crop&w=480&q=80",
        "UAE": "https://images.unsplash.com/photo-1512453979798-5ea266f8880c?auto=format&fit=crop&w=480&q=80",
        "MY": "https://images.unsplash.com/photo-1596422846543-75c6fc76491b?auto=format&fit=crop&w=480&q=80",
        "AU": "https://images.unsplash.com/photo-1506973030872-02f554ba1c9b?auto=format&fit=crop&w=480&q=80",
        "DE": "https://images.unsplash.com/photo-1467269204594-9661b134dd2b?auto=format&fit=crop&w=480&q=80",
        "SL": "https://images.unsplash.com/photo-1580099905225-c0eeb93c5bdf?auto=format&fit=crop&w=480&q=80",
    }
    for code, image_url in legacy.items():
        OriginCountry.objects.filter(country_code=code).update(image_url=image_url)


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0069_service_delete_set_null_applications"),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
