from django.db import migrations, models
import django.utils.timezone


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0041_staff_internal_messages"),
    ]

    state_operations = [
        migrations.CreateModel(
            name="IpSecuritySettings",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("daily_request_threshold", models.PositiveIntegerField(default=25)),
                ("alerts_enabled", models.BooleanField(default=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name_plural": "IP Security Settings",
                "db_table": "ip_security_settings",
            },
        ),
        migrations.CreateModel(
            name="BlockedIpAddress",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("ip_address", models.GenericIPAddressField(unique=True)),
                ("reason", models.TextField(blank=True)),
                ("is_active", models.BooleanField(default=True)),
                ("blocked_by_staff_id", models.BigIntegerField(blank=True, null=True)),
                ("blocked_by_name", models.CharField(blank=True, max_length=255)),
                ("blocked_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("unblocked_at", models.DateTimeField(blank=True, null=True)),
            ],
            options={
                "verbose_name_plural": "Blocked IP Addresses",
                "db_table": "blocked_ip_addresses",
                "ordering": ["-blocked_at"],
            },
        ),
    ]

    database_operations = [
        migrations.RunSQL(
            sql="""
                CREATE TABLE IF NOT EXISTS ip_security_settings (
                    id BIGINT AUTO_INCREMENT NOT NULL PRIMARY KEY,
                    daily_request_threshold INT UNSIGNED NOT NULL,
                    alerts_enabled BOOL NOT NULL,
                    updated_at DATETIME(6) NOT NULL
                )
            """,
            reverse_sql="DROP TABLE IF EXISTS ip_security_settings",
        ),
        migrations.RunSQL(
            sql="DROP TABLE IF EXISTS blocked_ip_addresses",
            reverse_sql=migrations.RunSQL.noop,
        ),
        migrations.RunSQL(
            sql="""
                CREATE TABLE IF NOT EXISTS blocked_ip_addresses (
                    id BIGINT AUTO_INCREMENT NOT NULL PRIMARY KEY,
                    ip_address CHAR(39) NOT NULL,
                    reason LONGTEXT NOT NULL,
                    is_active BOOL NOT NULL,
                    blocked_by_staff_id BIGINT NULL,
                    blocked_by_name VARCHAR(255) NOT NULL,
                    blocked_at DATETIME(6) NOT NULL,
                    unblocked_at DATETIME(6) NULL,
                    UNIQUE KEY blocked_ip_addresses_ip_address_uniq (ip_address)
                )
            """,
            reverse_sql="DROP TABLE IF EXISTS blocked_ip_addresses",
        ),
        migrations.RunSQL(
            sql="""
                INSERT INTO ip_security_settings (id, daily_request_threshold, alerts_enabled, updated_at)
                SELECT 1, 25, 1, NOW(6)
                FROM DUAL
                WHERE NOT EXISTS (SELECT 1 FROM ip_security_settings WHERE id = 1)
            """,
            reverse_sql=migrations.RunSQL.noop,
        ),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=state_operations,
            database_operations=database_operations,
        ),
    ]
