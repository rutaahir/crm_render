# Seed optional e-Visa travel questions and add date picker question type.

from django.db import migrations, models


EVISA_TYPES = ("evisa_1year", "evisa_5year")

TRAVEL_QUESTIONS = [
    (
        "intended_arrival_date",
        "Intended arrival date",
        "date",
        "Helpful if known — you can skip for now.",
    ),
    (
        "port_of_entry",
        "Port of entry",
        "text",
        "e.g. Delhi (DEL)",
    ),
    (
        "emergency_contact",
        "Emergency contact",
        "text",
        "Name and phone (optional)",
    ),
    (
        "address_in_india",
        "Address in India",
        "text",
        "Hotel name or complete residential address",
    ),
]


def seed_evisa_travel_questions(apps, schema_editor):
    Service = apps.get_model("core", "Service")
    ServiceQuestion = apps.get_model("core", "ServiceQuestion")

    for service in Service.objects.filter(service_type__in=EVISA_TYPES):
        max_order = (
            ServiceQuestion.objects.filter(service=service)
            .order_by("-display_order")
            .values_list("display_order", flat=True)
            .first()
        )
        base = int(max_order or 0)
        for index, (code, label, question_type, help_text) in enumerate(TRAVEL_QUESTIONS, start=1):
            ServiceQuestion.objects.update_or_create(
                service=service,
                code=code,
                defaults={
                    "label": label,
                    "question_type": question_type,
                    "options": [],
                    "help_text": help_text,
                    "is_required": False,
                    "display_order": base + index,
                    "is_active": True,
                },
            )


def unseed_evisa_travel_questions(apps, schema_editor):
    ServiceQuestion = apps.get_model("core", "ServiceQuestion")
    ServiceQuestion.objects.filter(
        service__service_type__in=EVISA_TYPES,
        code__in=[row[0] for row in TRAVEL_QUESTIONS],
    ).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0099_rename_staff_leave_date_9c2e1a_idx_staff_leave_date_403614_idx_and_more"),
    ]

    operations = [
        migrations.AlterField(
            model_name="servicequestion",
            name="question_type",
            field=models.CharField(
                choices=[
                    ("single", "Single choice"),
                    ("yes_no", "Yes / No"),
                    ("text", "Free text"),
                    ("date", "Date picker"),
                    ("country", "Country → State"),
                ],
                default="single",
                max_length=16,
            ),
        ),
        migrations.AlterField(
            model_name="application",
            name="emergency_contact",
            field=models.CharField(blank=True, max_length=255),
        ),
        migrations.RunPython(seed_evisa_travel_questions, unseed_evisa_travel_questions),
    ]
