from django.db import migrations, models


def populate_staff_usernames(apps, schema_editor):
    StaffUser = apps.get_model("core", "StaffUser")
    for row in StaffUser.objects.all().order_by("id"):
        if row.username:
            continue

        base = "staff"
        if row.email:
            base = row.email.split("@")[0].strip().lower() or "staff"

        candidate = base
        suffix = 1
        while StaffUser.objects.filter(username=candidate).exclude(id=row.id).exists():
            candidate = f"{base}{suffix}"
            suffix += 1

        row.username = candidate
        row.save(update_fields=["username"])


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0013_staff_audit_log"),
    ]

    operations = [
        migrations.AddField(
            model_name="staffuser",
            name="username",
            field=models.CharField(blank=True, max_length=150, null=True),
        ),
        migrations.AlterField(
            model_name="staffuser",
            name="email",
            field=models.EmailField(blank=True, max_length=254, null=True, unique=True),
        ),
        migrations.RunPython(populate_staff_usernames, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="staffuser",
            name="username",
            field=models.CharField(max_length=150, unique=True),
        ),
    ]
