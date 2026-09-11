# Fill missing DocumentRequirement.show_when_* from each service's questionnaire.
# Runtime checklist generation stays generic: it only reads these catalog fields.

from django.db import migrations


def _infer_gate(code: str, name: str):
    haystack = f"{code} {name}".lower().replace("_", " ").replace("-", " ").replace("/", " ")
    if not haystack.strip():
        return None
    if any(
        token in haystack
        for token in ("name change", "deed poll", "gazette", "name discrepancy", "name affidavit", "nainame")
    ):
        return ("nameChanged", "Yes")
    if "marriage outside" in haystack or ("outside india" in haystack and "marriage" in haystack):
        return ("marriageOutsideIndia", "Yes")
    if "spouse" in haystack:
        return ("maritalStatus", "Married")
    if "marriage" in haystack or "wedding" in haystack:
        return ("marriageOutsideIndia", "Yes")
    if any(token in haystack for token in ("divorce", "decree nisi", "decree absolute")):
        return ("maritalStatus", "Divorced")
    if "widow" in haystack:
        return ("maritalStatus", "Widowed")
    if any(
        token in haystack
        for token in (
            "father",
            "mother",
            "parent passport",
            "parents passport",
            "indian passport of parent",
            "consent letter",
            "single parent",
        )
    ):
        return ("ageGroup", "Child (under 20)")
    if "child" in haystack or "minor" in haystack:
        return ("ageGroup", "Child (under 20)")
    if "portugal" in haystack:
        return ("nationality", "Portugal")
    if "birth" in haystack and ("outside" in haystack or "apostille" in haystack or "parent proof" in haystack):
        return ("birthOutsideCore", "Yes")
    return None


def forwards(apps, schema_editor):
    DocumentRequirement = apps.get_model("core", "DocumentRequirement")
    ServiceQuestion = apps.get_model("core", "ServiceQuestion")

    question_codes_by_service = {}
    for row in ServiceQuestion.objects.filter(is_active=True).values_list("service_id", "code"):
        question_codes_by_service.setdefault(row[0], set()).add(row[1])

    for doc in DocumentRequirement.objects.filter(is_active=True):
        if (doc.show_when_question_code or "").strip():
            continue
        inferred = _infer_gate(doc.code or "", doc.name or "")
        if not inferred:
            continue
        qcode, expected = inferred
        if qcode not in question_codes_by_service.get(doc.service_id, set()):
            continue
        doc.show_when_question_code = qcode
        doc.show_when_value = expected
        doc.save(update_fields=["show_when_question_code", "show_when_value", "updated_at"])


def backwards(apps, schema_editor):
    return


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0110_alter_combogroup_combo_service"),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
