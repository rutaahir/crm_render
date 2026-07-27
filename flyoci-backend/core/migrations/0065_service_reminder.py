# ServiceReminder + send log (MySQL-safe: services.id is bigint, applications.id is int).

from django.db import migrations, models
import django.db.models.deletion


def drop_orphan_tables(apps, schema_editor):
    """Remove tables left by a failed CreateModel (no FKs / wrong service_id type)."""
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("DROP TABLE IF EXISTS service_reminder_send_logs")
        cursor.execute("DROP TABLE IF EXISTS service_reminders")


def noop_reverse(apps, schema_editor):
    pass


def align_fks_mysql(apps, schema_editor):
    if schema_editor.connection.vendor != "mysql":
        return
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("ALTER TABLE service_reminders MODIFY service_id bigint NOT NULL")
        cursor.execute("ALTER TABLE service_reminder_send_logs MODIFY reminder_id bigint NOT NULL")
        cursor.execute("ALTER TABLE service_reminder_send_logs MODIFY application_id int NOT NULL")

        def ensure_fk(table: str, constraint: str, column: str, ref_table: str, ref_column: str = "id"):
            cursor.execute(
                """
                SELECT CONSTRAINT_NAME
                FROM information_schema.TABLE_CONSTRAINTS
                WHERE TABLE_SCHEMA = DATABASE()
                  AND TABLE_NAME = %s
                  AND CONSTRAINT_TYPE = 'FOREIGN KEY'
                  AND CONSTRAINT_NAME = %s
                """,
                [table, constraint],
            )
            if cursor.fetchone():
                return
            cursor.execute(
                f"""
                ALTER TABLE {table}
                ADD CONSTRAINT {constraint}
                FOREIGN KEY ({column}) REFERENCES {ref_table} ({ref_column})
                """
            )

        ensure_fk(
            "service_reminders",
            "service_reminders_service_id_fk",
            "service_id",
            "services",
        )
        ensure_fk(
            "service_reminder_send_logs",
            "service_reminder_send_logs_reminder_id_fk",
            "reminder_id",
            "service_reminders",
        )
        ensure_fk(
            "service_reminder_send_logs",
            "service_reminder_send_logs_application_id_fk",
            "application_id",
            "applications",
        )


def drop_fks_mysql(apps, schema_editor):
    if schema_editor.connection.vendor != "mysql":
        return
    with schema_editor.connection.cursor() as cursor:
        for table in ("service_reminder_send_logs", "service_reminders"):
            cursor.execute(
                """
                SELECT CONSTRAINT_NAME
                FROM information_schema.TABLE_CONSTRAINTS
                WHERE TABLE_SCHEMA = DATABASE()
                  AND TABLE_NAME = %s
                  AND CONSTRAINT_TYPE = 'FOREIGN KEY'
                """,
                [table],
            )
            for (name,) in cursor.fetchall():
                cursor.execute(f"ALTER TABLE `{table}` DROP FOREIGN KEY `{name}`")


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0064_seed_express_fee_plans"),
    ]

    operations = [
        migrations.RunPython(drop_orphan_tables, noop_reverse),
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name="ServiceReminder",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("title", models.CharField(help_text="Short label for admin list.", max_length=120)),
                        (
                            "delay_days",
                            models.PositiveIntegerField(
                                help_text="Send this many days after the application is started."
                            ),
                        ),
                        ("email_subject", models.CharField(max_length=255)),
                        (
                            "email_body",
                            models.TextField(
                                help_text="Plain text message. Placeholders: {reference_number}, {service_name}, {customer_name}."
                            ),
                        ),
                        ("is_active", models.BooleanField(default=True)),
                        ("display_order", models.PositiveIntegerField(db_index=True, default=0)),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        ("updated_at", models.DateTimeField(auto_now=True)),
                        (
                            "service",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="reminders",
                                to="core.service",
                            ),
                        ),
                    ],
                    options={
                        "verbose_name": "Service reminder",
                        "verbose_name_plural": "Service reminders",
                        "db_table": "service_reminders",
                        "ordering": ["display_order", "id"],
                    },
                ),
                migrations.CreateModel(
                    name="ServiceReminderSendLog",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("sent_at", models.DateTimeField(auto_now_add=True)),
                        (
                            "application",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="reminder_send_logs",
                                to="core.application",
                            ),
                        ),
                        (
                            "reminder",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="send_logs",
                                to="core.servicereminder",
                            ),
                        ),
                    ],
                    options={
                        "verbose_name": "Service reminder send log",
                        "verbose_name_plural": "Service reminder send logs",
                        "db_table": "service_reminder_send_logs",
                        "ordering": ["-sent_at"],
                    },
                ),
                migrations.AddConstraint(
                    model_name="serviceremindersendlog",
                    constraint=models.UniqueConstraint(
                        fields=("reminder", "application"),
                        name="uniq_service_reminder_send_reminder_application",
                    ),
                ),
            ],
            database_operations=[
                migrations.RunSQL(
                    sql="""
                    CREATE TABLE IF NOT EXISTS service_reminders (
                        id bigint NOT NULL AUTO_INCREMENT PRIMARY KEY,
                        title varchar(120) NOT NULL,
                        delay_days integer unsigned NOT NULL,
                        email_subject varchar(255) NOT NULL,
                        email_body longtext NOT NULL,
                        is_active bool NOT NULL,
                        display_order integer unsigned NOT NULL,
                        created_at datetime(6) NOT NULL,
                        updated_at datetime(6) NOT NULL,
                        service_id bigint NOT NULL,
                        KEY service_reminders_display_order_idx (display_order)
                    );
                    """,
                    reverse_sql="DROP TABLE IF EXISTS service_reminders;",
                ),
                migrations.RunSQL(
                    sql="""
                    CREATE TABLE IF NOT EXISTS service_reminder_send_logs (
                        id bigint NOT NULL AUTO_INCREMENT PRIMARY KEY,
                        sent_at datetime(6) NOT NULL,
                        application_id int NOT NULL,
                        reminder_id bigint NOT NULL,
                        CONSTRAINT uniq_service_reminder_send_reminder_application UNIQUE (reminder_id, application_id)
                    );
                    """,
                    reverse_sql="DROP TABLE IF EXISTS service_reminder_send_logs;",
                ),
            ],
        ),
        migrations.RunPython(align_fks_mysql, drop_fks_mysql),
    ]
