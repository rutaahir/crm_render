"""DocumentDeletionRequest — user requests purge after service completion."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0076_mailcredential"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name="DocumentDeletionRequest",
                    fields=[
                        ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("status", models.CharField(
                            choices=[
                                ("pending", "Pending"),
                                ("approved", "Approved"),
                                ("rejected", "Rejected"),
                                ("executed", "Executed"),
                                ("cancelled", "Cancelled"),
                            ],
                            db_index=True,
                            default="pending",
                            max_length=20,
                        )),
                        ("reason", models.TextField(blank=True, default="")),
                        ("reference_number", models.CharField(blank=True, db_index=True, default="", max_length=64)),
                        ("file_number", models.CharField(blank=True, db_index=True, default="", max_length=64)),
                        ("customer_email", models.EmailField(blank=True, db_index=True, default="", max_length=254)),
                        ("service_name", models.CharField(blank=True, default="", max_length=255)),
                        ("service_type", models.CharField(blank=True, db_index=True, default="", max_length=64)),
                        ("requested_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                        ("reviewed_by_staff_id", models.PositiveBigIntegerField(blank=True, db_index=True, null=True)),
                        ("reviewed_by_name", models.CharField(blank=True, default="", max_length=255)),
                        ("reviewed_at", models.DateTimeField(blank=True, null=True)),
                        ("review_notes", models.TextField(blank=True, default="")),
                        ("executed_at", models.DateTimeField(blank=True, null=True)),
                        ("executed_by", models.CharField(
                            blank=True,
                            choices=[("user", "User"), ("staff", "Staff")],
                            default="",
                            max_length=20,
                        )),
                        ("updated_at", models.DateTimeField(auto_now=True)),
                        (
                            "application",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="document_deletion_requests",
                                to="core.application",
                            ),
                        ),
                        (
                            "user",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="document_deletion_requests",
                                to="core.user",
                            ),
                        ),
                    ],
                    options={
                        "db_table": "document_deletion_requests",
                        "ordering": ["-requested_at", "-id"],
                    },
                ),
                migrations.AddIndex(
                    model_name="documentdeletionrequest",
                    index=models.Index(fields=["status", "requested_at"], name="document_de_status_req_idx"),
                ),
                migrations.AddIndex(
                    model_name="documentdeletionrequest",
                    index=models.Index(fields=["service_type", "status"], name="document_de_svc_status_idx"),
                ),
                migrations.AddIndex(
                    model_name="documentdeletionrequest",
                    index=models.Index(fields=["application", "status"], name="document_de_app_status_idx"),
                ),
            ],
            database_operations=[
                migrations.RunSQL(
                    sql="""
                    DROP TABLE IF EXISTS document_deletion_requests;
                    CREATE TABLE document_deletion_requests (
                        id int NOT NULL AUTO_INCREMENT PRIMARY KEY,
                        status varchar(20) NOT NULL,
                        reason longtext NOT NULL,
                        reference_number varchar(64) NOT NULL,
                        file_number varchar(64) NOT NULL,
                        customer_email varchar(254) NOT NULL,
                        service_name varchar(255) NOT NULL,
                        service_type varchar(64) NOT NULL,
                        requested_at datetime(6) NOT NULL,
                        reviewed_by_staff_id bigint unsigned NULL,
                        reviewed_by_name varchar(255) NOT NULL,
                        reviewed_at datetime(6) NULL,
                        review_notes longtext NOT NULL,
                        executed_at datetime(6) NULL,
                        executed_by varchar(20) NOT NULL,
                        updated_at datetime(6) NOT NULL,
                        application_id int NOT NULL,
                        user_id bigint NOT NULL,
                        INDEX document_deletion_requests_status_1cbfedac (status),
                        INDEX document_deletion_requests_reference_number_0a2b2c86 (reference_number),
                        INDEX document_deletion_requests_file_number_a36a461e (file_number),
                        INDEX document_deletion_requests_customer_email_d15278db (customer_email),
                        INDEX document_deletion_requests_service_type_a728f20c (service_type),
                        INDEX document_deletion_requests_requested_at_1f3dfd0d (requested_at),
                        INDEX document_deletion_requests_reviewed_by_staff_id_idx (reviewed_by_staff_id),
                        INDEX document_de_status_req_idx (status, requested_at),
                        INDEX document_de_svc_status_idx (service_type, status),
                        INDEX document_de_app_status_idx (application_id, status),
                        CONSTRAINT document_deletion_re_application_id_fk
                            FOREIGN KEY (application_id) REFERENCES applications (id)
                            ON DELETE CASCADE,
                        CONSTRAINT document_deletion_requests_user_id_fk
                            FOREIGN KEY (user_id) REFERENCES users (id)
                            ON DELETE CASCADE
                    );
                    """,
                    reverse_sql="DROP TABLE IF EXISTS document_deletion_requests;",
                ),
            ],
        ),
    ]
