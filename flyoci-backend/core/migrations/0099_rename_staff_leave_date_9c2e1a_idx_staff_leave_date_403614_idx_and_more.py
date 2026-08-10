# Index rename / AutoField sync only — DB already has different index names.
# Do not run RenameIndex against MySQL (missing old names → error 1176).

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0098_adminalert_staff_help_needed"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[],
            state_operations=[
                migrations.RenameIndex(
                    model_name="staffleave",
                    new_name="staff_leave_date_403614_idx",
                    old_name="staff_leave_date_9c2e1a_idx",
                ),
                migrations.RenameIndex(
                    model_name="taskreassignrequest",
                    new_name="task_reassi_status_844a6b_idx",
                    old_name="task_reasig_status_crt_idx",
                ),
                migrations.RenameIndex(
                    model_name="taskreassignrequest",
                    new_name="task_reassi_task_id_c7f18b_idx",
                    old_name="task_reasig_task_status_idx",
                ),
                migrations.AlterField(
                    model_name="staffleave",
                    name="id",
                    field=models.AutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                migrations.AlterField(
                    model_name="taskreassignrequest",
                    name="id",
                    field=models.AutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                migrations.AlterField(
                    model_name="taskroutingrule",
                    name="id",
                    field=models.AutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                migrations.AlterField(
                    model_name="workloadsettings",
                    name="id",
                    field=models.AutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
            ],
        ),
    ]
