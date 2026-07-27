# ServiceQuestion catalog + conditional DocumentRequirement fields (MySQL-safe).

from django.db import migrations, models
import django.db.models.deletion


SHARED_QUESTIONS = [
    ("journeyType", "Is this first time OCI or conversion?", "single", ["First Time", "I Already Have One / Conversion"], 1),
    ("nationality", "Current nationality / previous Indian passport status", "single", ["British", "American", "Other"], 2),
    ("ageGroup", "Age group", "single", ["Child (under 18)", "Adult (18-60)", "Senior (60+)"], 3),
    ("maritalStatus", "Marital status", "single", ["Single", "Married", "Divorced", "Widowed"], 4),
    ("nameChanged", "Any name changes?", "yes_no", ["Yes", "No"], 5),
    ("birthOutsideCore", "Birth outside India / UK / US?", "yes_no", ["Yes", "No"], 6),
]

QUESTION_SERVICES = ("new_oci", "oci_renewal", "oci_update", "passport_renewal", "document_audit")

# Conditional document add-ons previously hardcoded in DocumentAuditJourney.
# Tuple: (code, name, description, mistakes, sample, is_mandatory, show_when_question_code, show_when_value)
CONDITIONAL_DOCS = {
    "new_oci": [
        ("name-affidavit", "Affidavit for Name Discrepancy", "Required if names differ across your documents.", "Missing sworn declaration or outdated details.", "Include all old and new names.", True, "nameChanged", "Yes"),
        ("birth-proof", "Birth / Parent Proof", "Birth proof or parent record, depending on the case.", "Mismatch in names, dates, or country details.", "Use an official certified copy.", True, "birthOutsideCore", "Yes"),
    ],
    "oci_renewal": [
        ("name-affidavit", "Affidavit for Name Discrepancy", "Required if names differ across your documents.", "Missing sworn declaration or outdated details.", "Include all old and new names.", True, "nameChanged", "Yes"),
        ("birth-proof", "Birth / Parent Proof", "Birth proof or parent record, depending on the case.", "Mismatch in names, dates, or country details.", "Use an official certified copy.", True, "birthOutsideCore", "Yes"),
    ],
    "oci_update": [
        ("name-affidavit", "Affidavit for Name Discrepancy", "Required if names differ across your documents.", "Missing sworn declaration or outdated details.", "Include all old and new names.", True, "nameChanged", "Yes"),
        ("birth-proof", "Birth / Parent Proof", "Birth proof or parent record, depending on the case.", "Mismatch in names, dates, or country details.", "Use an official certified copy.", True, "birthOutsideCore", "Yes"),
    ],
    "passport_renewal": [
        ("minor-birth-certificate", "Birth certificate", "Why needed: age and parent linkage for minor renewal. Accepted formats: PDF/JPG/PNG. Max size: 5MB.", "Unreadable names or dates.", "Certified copy with full details.", True, "ageGroup", "Child (under 18)"),
        ("minor-parents-passports", "Both parents' passports", "Why needed: parental identity verification. Accepted formats: PDF/JPG/PNG. Max size: 5MB.", "Only one parent passport uploaded.", "Include bio pages for both parents.", True, "ageGroup", "Child (under 18)"),
        ("minor-parents-address-proof", "Parents' proof of address", "Why needed: residency validation for minor application. Accepted formats: PDF/JPG/PNG. Max size: 5MB.", "Address mismatch with form.", "Recent utility bill or statement.", True, "ageGroup", "Child (under 18)"),
        ("minor-consent-single-parent", "Consent letter (if single parent)", "Why needed: legal consent where one guardian applies. Accepted formats: PDF/JPG/PNG. Max size: 5MB.", "Unsigned consent declaration.", "Signed letter with supporting proof.", False, "ageGroup", "Child (under 18)"),
        ("name-change-proof", "Name change proof (marriage certificate or deed poll or court order)", "Why needed: links old and new names across records. Accepted formats: PDF/JPG/PNG. Max size: 5MB.", "Document does not match passport name history.", "Upload official name-change proof.", True, "nameChanged", "Yes"),
        ("uk-brp-card", "BRP card (if applicable)", "Why needed: UK residence evidence when applicable. Accepted formats: PDF/JPG/PNG. Max size: 5MB.", "Expired BRP without explanation.", "Front and back clear copy.", False, "nationality", "British"),
        ("uk-visa-settlement", "UK visa or settlement proof", "Why needed: immigration status verification. Accepted formats: PDF/JPG/PNG. Max size: 5MB.", "No visible visa validity details.", "Upload visa vignette/settlement record.", True, "nationality", "British"),
        ("us-visa-green-card", "US visa or green card copy", "Why needed: lawful residence verification in US. Accepted formats: PDF/JPG/PNG. Max size: 5MB.", "Document edges cropped.", "Upload both sides where applicable.", True, "nationality", "American"),
        ("us-i94-record", "I-94 record (if applicable)", "Why needed: entry/status support for US residency. Accepted formats: PDF/JPG/PNG. Max size: 5MB.", "I-94 mismatch with passport details.", "Download latest I-94 and upload PDF.", False, "nationality", "American"),
        ("birth-proof", "Birth / Parent Proof", "Birth proof or parent record, depending on the case.", "Mismatch in names, dates, or country details.", "Use an official certified copy.", True, "birthOutsideCore", "Yes"),
    ],
    "document_audit": [
        ("any-existing-id", "Any Existing OCI / Visa / Passport Record", "We will use this to confirm the best service route.", "Uploading unrelated documents only.", "Upload anything current and relevant.", True, "", ""),
        ("name-affidavit", "Affidavit for Name Discrepancy", "Required if names differ across your documents.", "Missing sworn declaration or outdated details.", "Include all old and new names.", True, "nameChanged", "Yes"),
        ("birth-proof", "Birth / Parent Proof", "Birth proof or parent record, depending on the case.", "Mismatch in names, dates, or country details.", "Use an official certified copy.", True, "birthOutsideCore", "Yes"),
    ],
}


def align_service_fk_mysql(apps, schema_editor):
    """services.id is bigint in this MySQL DB; Django AutoField FK defaults to int."""
    if schema_editor.connection.vendor != "mysql":
        return
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("ALTER TABLE service_questions MODIFY service_id bigint NOT NULL")
        cursor.execute(
            """
            SELECT CONSTRAINT_NAME
            FROM information_schema.TABLE_CONSTRAINTS
            WHERE TABLE_SCHEMA = DATABASE()
              AND TABLE_NAME = 'service_questions'
              AND CONSTRAINT_TYPE = 'FOREIGN KEY'
              AND CONSTRAINT_NAME LIKE 'service_questions_service_id%%'
            """
        )
        existing = [row[0] for row in cursor.fetchall()]
        if not existing:
            cursor.execute(
                """
                ALTER TABLE service_questions
                ADD CONSTRAINT service_questions_service_id_fk
                FOREIGN KEY (service_id) REFERENCES services (id)
                """
            )


def drop_service_fk_mysql(apps, schema_editor):
    if schema_editor.connection.vendor != "mysql":
        return
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT CONSTRAINT_NAME
            FROM information_schema.TABLE_CONSTRAINTS
            WHERE TABLE_SCHEMA = DATABASE()
              AND TABLE_NAME = 'service_questions'
              AND CONSTRAINT_TYPE = 'FOREIGN KEY'
            """
        )
        for (name,) in cursor.fetchall():
            cursor.execute(f"ALTER TABLE service_questions DROP FOREIGN KEY `{name}`")


def seed_questionnaire(apps, schema_editor):
    Service = apps.get_model("core", "Service")
    ServiceQuestion = apps.get_model("core", "ServiceQuestion")
    DocumentRequirement = apps.get_model("core", "DocumentRequirement")

    for service_type in QUESTION_SERVICES:
        services = list(Service.objects.filter(service_type=service_type).order_by("id"))
        for service in services:
            for code, label, qtype, options, order in SHARED_QUESTIONS:
                ServiceQuestion.objects.update_or_create(
                    service=service,
                    code=code,
                    defaults={
                        "label": label,
                        "question_type": qtype,
                        "options": options,
                        "help_text": "",
                        "is_required": True,
                        "display_order": order,
                        "is_active": True,
                    },
                )

            for row in CONDITIONAL_DOCS.get(service_type, []):
                code, name, description, mistakes, sample, is_mandatory, when_q, when_v = row
                existing = DocumentRequirement.objects.filter(service=service, code=code).first()
                max_order = (
                    DocumentRequirement.objects.filter(service=service)
                    .order_by("-display_order")
                    .values_list("display_order", flat=True)
                    .first()
                )
                display_order = (int(max_order or 0) + 1) if not existing else existing.display_order
                DocumentRequirement.objects.update_or_create(
                    service=service,
                    code=code,
                    defaults={
                        "name": name,
                        "description": description,
                        "mistakes": mistakes,
                        "sample": sample,
                        "is_mandatory": is_mandatory,
                        "display_order": display_order,
                        "is_active": True,
                        "show_when_question_code": when_q,
                        "show_when_value": when_v,
                    },
                )


def unseed_questionnaire(apps, schema_editor):
    ServiceQuestion = apps.get_model("core", "ServiceQuestion")
    DocumentRequirement = apps.get_model("core", "DocumentRequirement")
    ServiceQuestion.objects.all().delete()
    conditional_codes = {row[0] for rows in CONDITIONAL_DOCS.values() for row in rows}
    DocumentRequirement.objects.filter(code__in=conditional_codes).filter(show_when_question_code__gt="").delete()
    DocumentRequirement.objects.filter(code="any-existing-id").delete()


def ensure_show_when_columns(apps, schema_editor):
    if schema_editor.connection.vendor != "mysql":
        # Non-MySQL: rely on state AddField having run via SeparateDatabaseAndState no-op
        # and create columns if missing via schema editor.
        DocumentRequirement = apps.get_model("core", "DocumentRequirement")
        table = DocumentRequirement._meta.db_table
        with schema_editor.connection.cursor() as cursor:
            columns = {
                row.name if hasattr(row, "name") else row[0]
                for row in schema_editor.connection.introspection.get_table_description(
                    cursor, table
                )
            }
        if "show_when_question_code" not in columns:
            schema_editor.execute(
                f"ALTER TABLE {table} ADD COLUMN show_when_question_code varchar(64) NOT NULL DEFAULT ''"
            )
        if "show_when_value" not in columns:
            schema_editor.execute(
                f"ALTER TABLE {table} ADD COLUMN show_when_value varchar(255) NOT NULL DEFAULT ''"
            )
        return

    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT COLUMN_NAME FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE()
              AND TABLE_NAME = 'document_requirements'
              AND COLUMN_NAME IN ('show_when_question_code', 'show_when_value')
            """
        )
        existing = {row[0] for row in cursor.fetchall()}
        if "show_when_question_code" not in existing:
            cursor.execute(
                "ALTER TABLE document_requirements ADD COLUMN show_when_question_code varchar(64) NOT NULL DEFAULT ''"
            )
        if "show_when_value" not in existing:
            cursor.execute(
                "ALTER TABLE document_requirements ADD COLUMN show_when_value varchar(255) NOT NULL DEFAULT ''"
            )


def drop_show_when_columns(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        if schema_editor.connection.vendor == "mysql":
            cursor.execute(
                """
                SELECT COLUMN_NAME FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE()
                  AND TABLE_NAME = 'document_requirements'
                  AND COLUMN_NAME IN ('show_when_question_code', 'show_when_value')
                """
            )
            existing = {row[0] for row in cursor.fetchall()}
            if "show_when_value" in existing:
                cursor.execute("ALTER TABLE document_requirements DROP COLUMN show_when_value")
            if "show_when_question_code" in existing:
                cursor.execute(
                    "ALTER TABLE document_requirements DROP COLUMN show_when_question_code"
                )
        else:
            try:
                cursor.execute("ALTER TABLE document_requirements DROP COLUMN show_when_value")
            except Exception:
                pass
            try:
                cursor.execute(
                    "ALTER TABLE document_requirements DROP COLUMN show_when_question_code"
                )
            except Exception:
                pass


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0055_easyflybooking_extra_amount"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name="ServiceQuestion",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("code", models.CharField(help_text="Stable answer key (e.g. journeyType, nameChanged).", max_length=64)),
                        ("label", models.CharField(max_length=512)),
                        (
                            "question_type",
                            models.CharField(
                                choices=[("single", "Single choice"), ("yes_no", "Yes / No"), ("text", "Free text")],
                                default="single",
                                max_length=16,
                            ),
                        ),
                        (
                            "options",
                            models.JSONField(
                                blank=True,
                                default=list,
                                help_text="List of option strings for single/yes_no questions.",
                            ),
                        ),
                        ("help_text", models.CharField(blank=True, default="", max_length=512)),
                        ("is_required", models.BooleanField(default=True)),
                        ("display_order", models.PositiveIntegerField(db_index=True, default=0)),
                        ("is_active", models.BooleanField(default=True)),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        ("updated_at", models.DateTimeField(auto_now=True)),
                        (
                            "service",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="questions",
                                to="core.service",
                            ),
                        ),
                    ],
                    options={
                        "verbose_name": "Service question",
                        "verbose_name_plural": "Service questions",
                        "db_table": "service_questions",
                        "ordering": ["display_order", "id"],
                    },
                ),
                migrations.AddConstraint(
                    model_name="servicequestion",
                    constraint=models.UniqueConstraint(
                        fields=("service", "code"), name="uniq_service_question_service_code"
                    ),
                ),
                migrations.AddField(
                    model_name="documentrequirement",
                    name="show_when_question_code",
                    field=models.CharField(
                        blank=True,
                        default="",
                        help_text="ServiceQuestion.code that gates this document. Blank = always show.",
                        max_length=64,
                    ),
                ),
                migrations.AddField(
                    model_name="documentrequirement",
                    name="show_when_value",
                    field=models.CharField(
                        blank=True,
                        default="",
                        help_text="Answer value that must match (exact). Blank with a question code = any non-empty answer.",
                        max_length=255,
                    ),
                ),
            ],
            database_operations=[
                migrations.RunSQL(
                    sql="""
                    CREATE TABLE IF NOT EXISTS service_questions (
                        id bigint NOT NULL AUTO_INCREMENT PRIMARY KEY,
                        code varchar(64) NOT NULL,
                        label varchar(512) NOT NULL,
                        question_type varchar(16) NOT NULL,
                        options json NOT NULL,
                        help_text varchar(512) NOT NULL,
                        is_required bool NOT NULL,
                        display_order integer unsigned NOT NULL,
                        is_active bool NOT NULL,
                        created_at datetime(6) NOT NULL,
                        updated_at datetime(6) NOT NULL,
                        service_id bigint NOT NULL,
                        CONSTRAINT uniq_service_question_service_code UNIQUE (service_id, code)
                    );
                    """,
                    reverse_sql="DROP TABLE IF EXISTS service_questions;",
                ),
            ],
        ),
        migrations.RunPython(align_service_fk_mysql, drop_service_fk_mysql),
        migrations.RunPython(ensure_show_when_columns, drop_show_when_columns),
        migrations.RunPython(seed_questionnaire, unseed_questionnaire),
    ]
