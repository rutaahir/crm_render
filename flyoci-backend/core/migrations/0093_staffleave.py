from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0092_rename_misc_chg_status_crt_idx_misc_charge_status_db4676_idx_and_more"),
    ]

    operations = [
        migrations.CreateModel(
            name="StaffLeave",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("date", models.DateField(db_index=True)),
                (
                    "leave_type",
                    models.CharField(
                        choices=[
                            ("full_day", "Full day"),
                            ("half_day", "Half day"),
                            ("sick", "Sick"),
                            ("other", "Other"),
                        ],
                        default="full_day",
                        max_length=20,
                    ),
                ),
                ("reason", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "marked_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="leave_entries_marked",
                        to="core.staffuser",
                    ),
                ),
                (
                    "staff",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="leave_entries",
                        to="core.staffuser",
                    ),
                ),
            ],
            options={
                "verbose_name": "Staff leave",
                "verbose_name_plural": "Staff leave",
                "db_table": "staff_leave",
                "ordering": ["-date", "staff_id"],
            },
        ),
        migrations.AddIndex(
            model_name="staffleave",
            index=models.Index(fields=["date", "leave_type"], name="staff_leave_date_9c2e1a_idx"),
        ),
        migrations.AddConstraint(
            model_name="staffleave",
            constraint=models.UniqueConstraint(fields=("staff", "date"), name="uniq_staff_leave_staff_date"),
        ),
    ]
