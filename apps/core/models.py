"""Persistence layer for core domain entities.

These ORM rows are NOT the source of truth — they are persistence shadows
of domain objects in `domain/core/`. The conversion lives in services.py.
"""
from django.db import models


class TeacherRecord(models.Model):
    name = models.CharField(max_length=64)
    email = models.EmailField(unique=True)
    department = models.CharField(max_length=16)
    title = models.CharField(max_length=32)

    def __str__(self) -> str:
        return f"{self.name} {self.title}"


class CourseRecord(models.Model):
    code = models.CharField(max_length=16, unique=True)
    name = models.CharField(max_length=128)
    credits = models.PositiveSmallIntegerField()
    teacher = models.ForeignKey(TeacherRecord, on_delete=models.PROTECT)
    category = models.CharField(
        max_length=16,
        choices=[("required", "必修"), ("elective", "選修"), ("ge", "通識")],
    )
    prereq_codes = models.JSONField(default=list, blank=True)
    timeslots = models.JSONField(default=list, blank=True)
    contact_email = models.EmailField(blank=True)
    office = models.CharField(max_length=64, blank=True)
    office_hours = models.CharField(max_length=128, blank=True)
    english_name = models.CharField(max_length=128, blank=True)
    classroom = models.CharField(max_length=64, blank=True)
    capacity = models.PositiveSmallIntegerField(default=0)
    add_rule = models.TextField(blank=True)
    reserved_capacity = models.PositiveSmallIntegerField(default=0)
    external_capacity = models.PositiveSmallIntegerField(default=0)
    description = models.TextField(blank=True)
    applicable_weeks = models.CharField(max_length=32, default="1-18")

    def __str__(self) -> str:
        return f"{self.code} {self.name}"


class StudentRecord(models.Model):
    """Persistence shadow of ``domain.core.student.Student``.

    ``enrolled_course_ids`` is a ``list[int]`` of ``CourseRecord.id`` values
    representing the CURRENT-TERM enrollment (operational state used by UC-1
    conflict filter and UC-3 planner). Historical completion records (per
    semester, with credits earned) live in
    ``apps.graduation.StudentCompletedCourseRecord`` — that's a separate FK
    table and is the source-of-truth for past terms / credit accounting.
    """

    student_id = models.CharField(max_length=16, unique=True)
    name = models.CharField(max_length=64)
    department = models.CharField(max_length=16)
    grade = models.PositiveSmallIntegerField()
    enrolled_course_ids = models.JSONField(default=list, blank=True)

    def __str__(self) -> str:
        return f"{self.student_id} {self.name}"

class SyllabusAnnouncementRecord(models.Model):
    notify_target = models.CharField(max_length=32, default="enrolled")
    course = models.ForeignKey(CourseRecord, on_delete=models.CASCADE)
    change_type = models.CharField(max_length=32)
    content = models.TextField()
    channels = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    published = models.BooleanField(default=True)

    def __str__(self) -> str:
        return f"{self.course.code} {self.change_type}"


