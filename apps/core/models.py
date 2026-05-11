"""Persistence layer for core domain entities.

These ORM rows are NOT the source of truth — they are persistence shadows
of domain objects in `domain/core/`. The conversion lives in services.py.
"""
from django.db import models


class TeacherRecord(models.Model):
    name = models.CharField(max_length=64)
    email = models.EmailField(unique=True)
    department = models.CharField(max_length=64, blank=True)
    title = models.CharField(max_length=32, blank=True)
    research_fields = models.CharField(max_length=255, blank=True)
    office = models.CharField(max_length=64, blank=True)
    office_hours = models.CharField(max_length=64, blank=True)
    website = models.URLField(blank=True)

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
    student_id = models.CharField(max_length=16, unique=True)
    name = models.CharField(max_length=64)
    department = models.CharField(max_length=16)
    grade = models.PositiveSmallIntegerField()

    def __str__(self) -> str:
        return f"{self.student_id} {self.name}"


class StudentCourseEnrollmentRecord(models.Model):
    """Single source of truth for student-course relationships.

    Each row represents one (student, course, semester) tuple with an
    explicit lifecycle ``status``. Replaces three older sources:
      - StudentRecord.enrolled_course_ids JSONField (PR #10, not yet merged)
      - apps.graduation.StudentCompletedCourseRecord (PR #3)
      - apps.graduation.StudentPlannedCourseRecord (PR #3)

    Status lifecycle::

        planned --(enroll)--> enrolled --(finish term)--> completed
                                  |
                                  +--(drop)--> dropped

    A student may take the same course in different semesters (e.g. retake
    for grade), so the unique constraint is (student, course, semester).
    """

    class Status(models.TextChoices):
        PLANNED = "planned", "計畫修課"
        ENROLLED = "enrolled", "本學期修課中"
        COMPLETED = "completed", "已完成"
        DROPPED = "dropped", "已退選"

    student = models.ForeignKey(
        StudentRecord,
        on_delete=models.CASCADE,
        related_name="course_enrollments",
    )
    course = models.ForeignKey(
        CourseRecord,
        on_delete=models.PROTECT,
        related_name="enrollments",
    )
    semester = models.CharField(max_length=16)
    status = models.CharField(max_length=16, choices=Status.choices)
    grade = models.CharField(max_length=4, blank=True)
    credits_earned = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["student", "course", "semester"],
                name="unique_student_course_semester",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.student} - {self.course.code} ({self.semester}, {self.status})"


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


