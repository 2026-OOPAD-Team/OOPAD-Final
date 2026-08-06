"""Persistence layer for core domain entities.

These ORM rows are NOT the source of truth — they are persistence shadows
of domain objects in `domain/core/`. The conversion lives in services.py.
"""
import re

from django.db import models

# 通識 catalog names carry an admission-cohort annotation suffix, e.g.
# 「西洋古典音樂 [ 97-105入學：藝術與美感 ；109起入學：人文藝術 ]」.
# Stored names keep the suffix (source fidelity); display layers show
# the base name and surface the annotation as hover info instead.
_NAME_ANNOTATION_RE = re.compile(
    r"^(?P<base>.*?)\s*\[\s*(?P<note>[^\]]*入學[^\]]*?)\s*\]\s*$",
)


def split_course_annotation(name: str) -> tuple[str, str]:
    """Split a catalog course name into (display name, 入學 annotation).

    Names without the bracket annotation come back unchanged with an
    empty annotation string.
    """
    match = _NAME_ANNOTATION_RE.match(name or "")
    if match is None:
        return (name or "").strip(), ""
    return match.group("base").strip(), match.group("note").strip()


class TeacherRecord(models.Model):
    name = models.CharField(max_length=64)
    email = models.EmailField(unique=True)
    department = models.CharField(max_length=64, blank=True)
    title = models.CharField(max_length=32, blank=True)
    research_fields = models.CharField(max_length=255, blank=True)
    office = models.CharField(max_length=64, blank=True)
    office_hours = models.CharField(max_length=64, blank=True)
    website = models.URLField(blank=True)
    # Multi-school support — defaults to NTNU so existing rows keep their
    # semantics after the migration runs without manual fixup.
    school = models.CharField(max_length=16, default="ntnu")

    def __str__(self) -> str:
        return f"{self.name} {self.title}"


class CourseRecord(models.Model):
    """核心課程目錄，代表系統內建或已認證的標準課程。

    ``school`` partitions the catalog so the same ``code`` value (e.g.
    ``"GE1001"``) can exist for multiple schools without colliding on
    the unique constraint. Pre-multi-school rows all sit under
    ``"ntnu"``.

    ``timeslots`` is a list of dicts. Old shape::

        {"day": 1, "period": 3}

    Extended shape (additive, optional fields)::

        {
            "day": 1,
            "period": 3,
            "period_code": "3",
            "start_time": "10:20",
            "end_time": "11:10",
            "school": "ntnu"
        }

    ``apps.core.services._timeslot_from_dict`` reads either shape so
    legacy fixtures keep working.
    """
    # Field widths sized to match CourseOffering since real NTNU data
    # exceeds the original conservative limits (course names up to
    # ~120 full-width characters, classrooms with cross-listed rooms).
    code = models.CharField(max_length=16)
    school = models.CharField(max_length=16, default="ntnu")
    name = models.CharField(max_length=512)
    credits = models.PositiveSmallIntegerField()
    teacher = models.ForeignKey(
        TeacherRecord, on_delete=models.PROTECT, null=True, blank=True
    )
    category = models.CharField(
        max_length=16,
        choices=[("required", "必修"), ("elective", "選修"), ("ge", "通識")],
    )
    prereq_codes = models.JSONField(default=list, blank=True)
    timeslots = models.JSONField(default=list, blank=True)
    contact_email = models.EmailField(blank=True)
    office = models.CharField(max_length=64, blank=True)
    office_hours = models.CharField(max_length=128, blank=True)
    english_name = models.CharField(max_length=1024, blank=True)
    classroom = models.CharField(max_length=512, blank=True)
    capacity = models.PositiveSmallIntegerField(default=0)
    add_rule = models.TextField(blank=True)
    reserved_capacity = models.PositiveSmallIntegerField(default=0)
    external_capacity = models.PositiveSmallIntegerField(default=0)
    description = models.TextField(blank=True)
    applicable_weeks = models.CharField(max_length=32, default="1-18")

    class Meta:
        constraints = [
            # Code is unique within a school; the same code text may
            # legitimately appear under another school (e.g. shared
            # cross-listed codes between universities).
            models.UniqueConstraint(
                fields=["school", "code"],
                name="unique_course_per_school",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.code} {self.name}"

    @property
    def display_name(self) -> str:
        """Course name without the 通識 admission-cohort annotation."""
        return split_course_annotation(self.name)[0]

    @property
    def name_annotation(self) -> str:
        """The 入學 annotation (empty for most courses); hover info."""
        return split_course_annotation(self.name)[1]


class CourseOffering(models.Model):
    """各學期實際開課資料 (Course Offerings)。"""
    school = models.CharField(max_length=16)
    year = models.PositiveSmallIntegerField()
    term = models.PositiveSmallIntegerField()
    serial_number = models.CharField(max_length=16)
    course_code = models.CharField(max_length=16)

    name = models.CharField(max_length=512)
    department = models.CharField(max_length=256, blank=True)
    credits = models.PositiveSmallIntegerField()
    teacher_name = models.CharField(max_length=256, blank=True)
    category = models.CharField(max_length=16)
    classroom = models.CharField(max_length=512, blank=True)
    campus = models.CharField(max_length=32, blank=True)
    capacity = models.PositiveSmallIntegerField(default=0)

    add_rule = models.TextField(blank=True)
    description = models.TextField(blank=True)
    english_name = models.CharField(max_length=1024, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["school", "year", "term", "serial_number"],
                name="unique_course_offering",
            ),
        ]

    def __str__(self) -> str:
        return f"[{self.school} {self.year}-{self.term}] {self.serial_number} {self.name}"


class CourseTermScheduleOverride(models.Model):
    """A teacher's per-term correction of when / where a course meets.

    Scheduling data belongs to a term, not to the catalog: readers take
    it from that term's ``CourseOffering`` (see
    ``apps.core.term_schedule``). A teacher editing UC-18 must still be
    able to move their own class, and that edit must survive a re-import
    of the same term — ``import_term_offerings._sync_timeslots``
    rewrites ``CourseOfferingTimeSlot`` wholesale, so writing the edit
    onto the offering would be reverted the next time the operator ran
    the importer. This table is the one place neither importer touches,
    which is why the override lives here instead of on the offering.

    The row is written only while the teacher's schedule differs from
    what the term's own data says; editing the time back to the
    offering's deletes it, so an override never outlives the
    disagreement that created it. ``CourseRecord.timeslots`` keeps
    carrying the edit as well (the portal's own form reads it, and it is
    the fallback for terms that have no offering), so nothing here is
    the sole copy of a teacher's work.

    Keyed by course + term rather than by offering because enrolment,
    the catalog and the portal are all per course code: one term can
    list the same code under several 開課序號, and the portal edits the
    course, not a section.
    """

    course = models.ForeignKey(
        CourseRecord,
        on_delete=models.CASCADE,
        related_name="schedule_overrides",
    )
    year = models.PositiveSmallIntegerField()
    term = models.PositiveSmallIntegerField()
    # Same JSON shape as ``CourseRecord.timeslots`` so both go through
    # ``apps.core.services._timeslot_from_dict`` unchanged.
    timeslots = models.JSONField(default=list, blank=True)
    classroom = models.CharField(max_length=512, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["course", "year", "term"],
                name="unique_course_term_schedule_override",
            ),
        ]

    def __str__(self) -> str:
        return f"[{self.year}-{self.term}] {self.course.code} schedule override"


class SchoolPeriodSchedule(models.Model):
    """定義各校與各校區節次與時間的對應關係。"""
    school = models.CharField(max_length=16)
    campus = models.CharField(max_length=32, blank=True)
    period_code = models.CharField(max_length=8)
    start_time = models.TimeField()
    end_time = models.TimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["school", "campus", "period_code"],
                name="unique_school_campus_period",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.school} - {self.period_code} ({self.start_time}-{self.end_time})"


class CourseOfferingTimeSlot(models.Model):
    """課程時段，包含冗餘的絕對時間以優化衝堂查詢。"""
    offering = models.ForeignKey(
        CourseOffering, on_delete=models.CASCADE, related_name="timeslots"
    )
    day = models.PositiveSmallIntegerField()  # 1-7
    period_code = models.CharField(max_length=8)
    start_time = models.TimeField()
    end_time = models.TimeField()

    class Meta:
        indexes = [
            models.Index(fields=["day", "start_time", "end_time"]),
        ]

    def __str__(self) -> str:
        return f"{self.offering.serial_number}: {self.day} {self.period_code}"


class StudentRecord(models.Model):
    student_id = models.CharField(max_length=16, unique=True)
    name = models.CharField(max_length=64)
    department = models.CharField(max_length=16)
    grade = models.PositiveSmallIntegerField()
    # Multi-school support — pins enrolment / catalog queries to the
    # student's home school. UC-9 etc. use this to filter the catalog
    # before listing candidates.
    school = models.CharField(max_length=16, default="ntnu")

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
