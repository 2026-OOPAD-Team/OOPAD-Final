"""Add per-semester CourseOffering tables and make CourseRecord.teacher nullable.

NTNU course catalogs are imported without verified teacher records
(JSON only has names), so the catalog FK must allow null until a
teacher claims their courses. The new offering / schedule tables back
UC-9 four-year planning and time-aware conflict analysis.
"""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0014_alter_teacherrecord_department_and_more"),
    ]

    operations = [
        migrations.AlterField(
            model_name="courserecord",
            name="teacher",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                to="core.teacherrecord",
            ),
        ),
        migrations.CreateModel(
            name="CourseOffering",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("school", models.CharField(max_length=16)),
                ("year", models.PositiveSmallIntegerField()),
                ("term", models.PositiveSmallIntegerField()),
                ("serial_number", models.CharField(max_length=16)),
                ("course_code", models.CharField(max_length=16)),
                ("name", models.CharField(max_length=512)),
                ("department", models.CharField(blank=True, max_length=256)),
                ("credits", models.PositiveSmallIntegerField()),
                ("teacher_name", models.CharField(blank=True, max_length=256)),
                ("category", models.CharField(max_length=16)),
                ("classroom", models.CharField(blank=True, max_length=512)),
                ("campus", models.CharField(blank=True, max_length=32)),
                ("capacity", models.PositiveSmallIntegerField(default=0)),
                ("add_rule", models.TextField(blank=True)),
                ("description", models.TextField(blank=True)),
                ("english_name", models.CharField(blank=True, max_length=1024)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(
                        fields=("school", "year", "term", "serial_number"),
                        name="unique_course_offering",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="SchoolPeriodSchedule",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("school", models.CharField(max_length=16)),
                ("campus", models.CharField(blank=True, max_length=32)),
                ("period_code", models.CharField(max_length=8)),
                ("start_time", models.TimeField()),
                ("end_time", models.TimeField()),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(
                        fields=("school", "campus", "period_code"),
                        name="unique_school_campus_period",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="CourseOfferingTimeSlot",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("day", models.PositiveSmallIntegerField()),
                ("period_code", models.CharField(max_length=8)),
                ("start_time", models.TimeField()),
                ("end_time", models.TimeField()),
                ("offering", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="timeslots",
                    to="core.courseoffering",
                )),
            ],
            options={
                "indexes": [
                    models.Index(
                        fields=["day", "start_time", "end_time"],
                        name="core_course_day_a44856_idx",
                    ),
                ],
            },
        ),
    ]
