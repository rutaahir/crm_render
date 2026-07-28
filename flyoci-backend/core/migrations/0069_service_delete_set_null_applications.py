# Allow hard-deleting catalog services even when applications exist.
# MySQL: align service_id types with services.id, then SET NULL / CASCADE.

from django.db import migrations, models
import django.db.models.deletion


def _services_id_type(cursor) -> str:
    cursor.execute(
        """
        SELECT COLUMN_TYPE
        FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'services'
          AND COLUMN_NAME = 'id'
        """
    )
    row = cursor.fetchone()
    return (row[0] if row else "int").lower()


def _drop_fks_on_column(cursor, table_name: str, column_name: str = "service_id") -> None:
    cursor.execute(
        """
        SELECT CONSTRAINT_NAME
        FROM information_schema.KEY_COLUMN_USAGE
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = %s
          AND COLUMN_NAME = %s
          AND REFERENCED_TABLE_NAME IS NOT NULL
        """,
        [table_name, column_name],
    )
    for (name,) in cursor.fetchall():
        cursor.execute(f"ALTER TABLE `{table_name}` DROP FOREIGN KEY `{name}`")


def apply_mysql_service_delete_rules(apps, schema_editor):
    if schema_editor.connection.vendor != "mysql":
        return

    with schema_editor.connection.cursor() as cursor:
        id_type = _services_id_type(cursor)
        # Prefer exact services.id type (int / bigint / unsigned variants).
        nullable_type = id_type
        not_null_type = id_type

        # applications.service → nullable, ON DELETE SET NULL
        cursor.execute(
            """
            SELECT COUNT(*)
            FROM information_schema.TABLES
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'applications'
            """
        )
        if cursor.fetchone()[0]:
            _drop_fks_on_column(cursor, "applications", "service_id")
            cursor.execute(f"ALTER TABLE applications MODIFY service_id {nullable_type} NULL")
            cursor.execute(
                """
                ALTER TABLE applications
                ADD CONSTRAINT applications_service_id_fk
                FOREIGN KEY (service_id) REFERENCES services (id)
                ON DELETE SET NULL
                """
            )

        for table, constraint in (
            ("hub_country_service_offerings", "hub_country_service_offerings_service_id_fk"),
            ("hub_city_service_offerings", "hub_city_service_offerings_service_id_fk"),
            ("origin_country_visa_options", "origin_country_visa_options_service_id_fk"),
        ):
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM information_schema.TABLES
                WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s
                """,
                [table],
            )
            if not cursor.fetchone()[0]:
                continue
            _drop_fks_on_column(cursor, table, "service_id")
            cursor.execute(f"ALTER TABLE `{table}` MODIFY service_id {not_null_type} NOT NULL")
            cursor.execute(
                f"""
                ALTER TABLE `{table}`
                ADD CONSTRAINT `{constraint}`
                FOREIGN KEY (service_id) REFERENCES services (id)
                ON DELETE CASCADE
                """
            )


def noop_reverse(apps, schema_editor):
    return


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0068_servicequestion_cascading_options"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.AlterField(
                    model_name="application",
                    name="service",
                    field=models.ForeignKey(
                        blank=True,
                        help_text="Catalog service. Null if the service was deleted from the admin catalog.",
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="applications",
                        to="core.service",
                    ),
                ),
                migrations.AlterField(
                    model_name="origincountryvisaoption",
                    name="service",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="origin_country_visa_options",
                        to="core.service",
                    ),
                ),
                migrations.AlterField(
                    model_name="countryserviceoffering",
                    name="service",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="country_offerings",
                        to="core.service",
                    ),
                ),
                migrations.AlterField(
                    model_name="cityserviceoffering",
                    name="service",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="city_offerings",
                        to="core.service",
                    ),
                ),
            ],
            database_operations=[
                migrations.RunPython(apply_mysql_service_delete_rules, noop_reverse),
            ],
        ),
    ]
