from decimal import Decimal

from django.db import migrations, models
import django.db.models.deletion


# Base (non-conditional) checklists from DocumentAuditJourney.defaultDocuments + e-Visa upload.
# Answer-driven add-ons stay in frontend until P4.
SEED_REQUIREMENTS = {
    "new_oci": [
        ("passport", "Current Passport Bio Page", "Clear scan of the current passport photo page.", "Cut-off edges, glare, or unreadable MRZ.", "Use a clear full-page scan.", True),
        ("proof-origin", "Proof of Indian Origin", "Birth certificate, old passport or parent proof as applicable.", "Wrong name format or incomplete parent details.", "Match names carefully with passport.", True),
        ("photo", "OCI Photo", "Recent photo meeting OCI specification.", "Background, size, or head position errors.", "Use a plain light background.", True),
        ("address", "UK / US Address Proof", "Utility bill, council tax, or residence document.", "Outdated address or unclear issue date.", "Use a recent proof document.", True),
    ],
    "oci_renewal": [
        ("current-passport", "Current Passport Bio Page", "Passport page with current details.", "Expired scan or cropped details.", "Keep the full page visible.", True),
        ("old-oci", "Old OCI Card / Details", "Existing OCI card or reference copy.", "Missing OCI number or unreadable reference.", "Upload the clearest card image.", True),
        ("new-passport", "New Passport Details", "New passport biodata page if passport changed.", "Mixing old and new passport pages.", "Use the newest passport.", True),
        ("photo-renewal", "Recent Photo", "Current photo according to OCI standards.", "Incorrect crop or background.", "Use a plain background.", True),
    ],
    "oci_update": [
        ("oci-card", "OCI Card / Reference", "Existing OCI card or file reference.", "Wrong file number or blurry scan.", "Upload the latest OCI record.", True),
        ("updated-passport", "Updated Passport", "New passport bio page if passport changed.", "Old passport page uploaded by mistake.", "Use the new passport only.", True),
        ("address-update", "Address / Status Proof", "Residence proof or supporting update document.", "Wrong address date or incomplete proof.", "Use a recent document.", True),
        ("update-photo", "Passport Size Photo", "Current compliant photo for the update.", "Shadow, tilt, or wrong size.", "Use a simple background.", True),
    ],
    "passport_renewal": [
        (
            "current-passport-all-pages",
            "Current Indian passport (all pages scan)",
            "Why needed: verifies existing identity and stamping history. Accepted formats: PDF/JPG/PNG. Max size: 5MB.",
            "Missing pages or blurred scans.",
            "Upload one clear merged PDF or ordered image set.",
            True,
        ),
        (
            "old-expired-passport",
            "Old or expired passport (if any)",
            "Why needed: previous passport linkage for renewal continuity. Accepted formats: PDF/JPG/PNG. Max size: 5MB.",
            "Skipping this when an old passport exists.",
            "Include old booklet bio/signature pages.",
            False,
        ),
        (
            "address-proof",
            "Proof of address (UK/US utility bill or bank statement)",
            "Why needed: confirms current residence for jurisdiction checks. Accepted formats: PDF/JPG/PNG. Max size: 5MB.",
            "Outdated document or cropped address.",
            "Use a recent statement with full name and address.",
            True,
        ),
        (
            "recent-photo-35x45",
            "Recent passport photograph (white background, 35mm x 45mm)",
            "Why needed: submission photo compliance. Accepted formats: PDF/JPG/PNG. Max size: 5MB.",
            "Wrong dimensions or dark background.",
            "Front-facing image with proper lighting.",
            True,
        ),
        (
            "completed-renewal-form",
            "Completed application form",
            "Why needed: official data capture for renewal request. Accepted formats: PDF/JPG/PNG. Max size: 5MB.",
            "Unsigned fields and incomplete sections.",
            "Ensure all mandatory sections are completed.",
            True,
        ),
    ],
    "apostille": [
        ("document-copy", "Document copy for Apostille", "Upload the document that requires apostille/legalization.", "Uploading partial pages or unreadable scans.", "Use full, clear PDF or high-resolution image.", True),
        ("identity-proof", "Applicant ID proof", "Passport or national ID of the applicant/requester.", "Expired ID or cropped identity page.", "Upload the full biodata/ID card image.", True),
        ("address-proof", "Current address proof", "Recent utility bill, bank statement, or residence document.", "Old address proof or mismatched name.", "Use a recent proof with visible issue date.", True),
        ("authorization-letter", "Authorization letter (if applicable)", "Authorization letter when someone applies on behalf of applicant.", "Unsigned letter or missing applicant details.", "Signed authorization with applicant details.", False),
    ],
    "document_audit": [
        ("passport-generic", "Passport Bio Page", "We will confirm the exact required document set next.", "Uploading the wrong document type.", "Start with the main ID page.", True),
        ("photo-generic", "Recent Photo", "A clear compliant photo for the chosen route.", "Poor background or crop.", "Use a plain light background.", True),
        ("address-generic", "Address Proof", "Proof of current residence.", "Old address or unreadable scan.", "Use a recent proof.", True),
    ],
    "evisa_1year": [
        ("passport_bio_page", "Passport bio page", "Clear scan of the passport biodata page.", "Cut-off edges or glare.", "Upload a full-page scan.", True),
        ("applicant_photograph", "Applicant photograph", "Recent compliant photograph.", "Wrong background or crop.", "Use a plain light background.", True),
    ],
    "evisa_5year": [
        ("passport_bio_page", "Passport bio page", "Clear scan of the passport biodata page.", "Cut-off edges or glare.", "Upload a full-page scan.", True),
        ("applicant_photograph", "Applicant photograph", "Recent compliant photograph.", "Wrong background or crop.", "Use a plain light background.", True),
    ],
}

SERVICE_DEFAULTS = {
    "document_audit": {
        "service_name": "Document Audit",
        "description": "Document readiness audit before application.",
        "base_fee": Decimal("15.00"),
        "government_fee": Decimal("0.00"),
        "total_fee": Decimal("15.00"),
        "audit_fee": Decimal("15.00"),
        "category": "audit",
        "is_active": False,
        "processing_time_days": 1,
    },
}


def _ensure_service(Service, service_type: str):
    existing = Service.objects.filter(service_type=service_type).order_by("id").first()
    if existing:
        return existing
    defaults = SERVICE_DEFAULTS.get(
        service_type,
        {
            "service_name": service_type.replace("_", " ").title(),
            "description": "",
            "base_fee": Decimal("0.00"),
            "government_fee": Decimal("0.00"),
            "total_fee": Decimal("0.00"),
            "audit_fee": Decimal("15.00"),
            "category": "other",
            "is_active": False,
            "processing_time_days": None,
        },
    )
    return Service.objects.create(service_type=service_type, **defaults)


def seed_document_requirements(apps, schema_editor):
    Service = apps.get_model("core", "Service")
    DocumentRequirement = apps.get_model("core", "DocumentRequirement")

    for service_type, rows in SEED_REQUIREMENTS.items():
        service = _ensure_service(Service, service_type)
        for order, row in enumerate(rows, start=1):
            code, name, description, mistakes, sample, is_mandatory = row
            DocumentRequirement.objects.update_or_create(
                service=service,
                code=code,
                defaults={
                    "name": name,
                    "description": description,
                    "mistakes": mistakes,
                    "sample": sample,
                    "is_mandatory": is_mandatory,
                    "display_order": order,
                    "is_active": True,
                },
            )


def unseed_document_requirements(apps, schema_editor):
    DocumentRequirement = apps.get_model("core", "DocumentRequirement")
    codes_by_type = {stype: [row[0] for row in rows] for stype, rows in SEED_REQUIREMENTS.items()}
    Service = apps.get_model("core", "Service")
    for service_type, codes in codes_by_type.items():
        service_ids = list(Service.objects.filter(service_type=service_type).values_list("id", flat=True))
        if service_ids:
            DocumentRequirement.objects.filter(service_id__in=service_ids, code__in=codes).delete()


def align_service_fk_mysql(apps, schema_editor):
    """services.id is bigint in this MySQL DB; Django AutoField FK defaults to int."""
    if schema_editor.connection.vendor != "mysql":
        return
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            "ALTER TABLE document_requirements MODIFY service_id bigint NOT NULL"
        )
        cursor.execute(
            """
            SELECT CONSTRAINT_NAME
            FROM information_schema.TABLE_CONSTRAINTS
            WHERE TABLE_SCHEMA = DATABASE()
              AND TABLE_NAME = 'document_requirements'
              AND CONSTRAINT_TYPE = 'FOREIGN KEY'
              AND CONSTRAINT_NAME LIKE 'document_requirements_service_id%%'
            """
        )
        existing = [row[0] for row in cursor.fetchall()]
        if not existing:
            cursor.execute(
                """
                ALTER TABLE document_requirements
                ADD CONSTRAINT document_requirements_service_id_fk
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
              AND TABLE_NAME = 'document_requirements'
              AND CONSTRAINT_TYPE = 'FOREIGN KEY'
            """
        )
        for (name,) in cursor.fetchall():
            cursor.execute(f"ALTER TABLE document_requirements DROP FOREIGN KEY `{name}`")


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0052_service_category_and_audit_fee"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name="DocumentRequirement",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("code", models.CharField(help_text="Stable checklist id used by upload UI (e.g. passport, old-oci).", max_length=64)),
                        ("name", models.CharField(max_length=255)),
                        ("description", models.TextField(blank=True)),
                        ("mistakes", models.TextField(blank=True, help_text="Common mistakes shown in the audit journey.")),
                        ("sample", models.TextField(blank=True, help_text="Sample guidance shown in the audit journey.")),
                        ("is_mandatory", models.BooleanField(default=True)),
                        ("display_order", models.PositiveIntegerField(db_index=True, default=0)),
                        ("is_active", models.BooleanField(default=True)),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        ("updated_at", models.DateTimeField(auto_now=True)),
                        (
                            "service",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="document_requirements",
                                to="core.service",
                            ),
                        ),
                    ],
                    options={
                        "verbose_name": "Document requirement",
                        "verbose_name_plural": "Document requirements",
                        "db_table": "document_requirements",
                        "ordering": ["display_order", "id"],
                    },
                ),
                migrations.AddConstraint(
                    model_name="documentrequirement",
                    constraint=models.UniqueConstraint(
                        fields=("service", "code"), name="uniq_document_requirement_service_code"
                    ),
                ),
            ],
            database_operations=[
                migrations.RunSQL(
                    sql="""
                    CREATE TABLE IF NOT EXISTS document_requirements (
                        id bigint NOT NULL AUTO_INCREMENT PRIMARY KEY,
                        code varchar(64) NOT NULL,
                        name varchar(255) NOT NULL,
                        description longtext NOT NULL,
                        mistakes longtext NOT NULL,
                        sample longtext NOT NULL,
                        is_mandatory bool NOT NULL,
                        display_order integer unsigned NOT NULL,
                        is_active bool NOT NULL,
                        created_at datetime(6) NOT NULL,
                        updated_at datetime(6) NOT NULL,
                        service_id bigint NOT NULL,
                        CONSTRAINT uniq_document_requirement_service_code UNIQUE (service_id, code)
                    );
                    """,
                    reverse_sql="DROP TABLE IF EXISTS document_requirements;",
                ),
            ],
        ),
        migrations.RunPython(align_service_fk_mysql, drop_service_fk_mysql),
        migrations.RunPython(seed_document_requirements, unseed_document_requirements),
    ]
