from django.db import models

from apps.core.models import CourseRecord, StudentRecord


class GraduationRequirementRecord(models.Model):
    class IdentityType(models.TextChoices):
        MAJOR = "major", "主修"
        DOUBLE_MAJOR = "double_major", "雙主修"
        MINOR = "minor", "輔修"
        PROGRAM = "program", "學程"

    identity_type = models.CharField(
        max_length=16,
        choices=IdentityType.choices,
    )
    code = models.CharField(max_length=16)
    name = models.CharField(max_length=64)
    academic_year = models.PositiveSmallIntegerField()
    total_required_credits = models.PositiveSmallIntegerField()

    def __str__(self) -> str:
        return f"{self.academic_year} {self.name}"


class RequirementRuleRecord(models.Model):
    requirement = models.ForeignKey(
        GraduationRequirementRecord,
        on_delete=models.CASCADE,
        related_name="rules",
    )
    name = models.CharField(max_length=64)
    code_prefix = models.CharField(max_length=16)
    min_credits = models.PositiveSmallIntegerField()
    max_credits = models.PositiveSmallIntegerField(null=True, blank=True)

    def __str__(self) -> str:
        return f"{self.requirement.name} - {self.name}"


class RequirementCourseRecord(models.Model):
    """Link from a graduation rule to a specific course that satisfies it.

    ``is_required=True`` means the course is mandatory for the rule;
    False means it counts toward the rule's credits but is not on its own
    required (e.g., elective pool members).
    """

    rule = models.ForeignKey(
        RequirementRuleRecord,
        on_delete=models.CASCADE,
        related_name="course_requirements",
    )
    course = models.ForeignKey(
        CourseRecord,
        on_delete=models.PROTECT,
        related_name="graduation_requirement_links",
    )
    is_required = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["rule", "course"],
                name="unique_requirement_course",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.rule.name} - {self.course.code}"


class StudentIdentityRecord(models.Model):
    student = models.ForeignKey(
        StudentRecord,
        on_delete=models.CASCADE,
        related_name="graduation_identities",
    )
    requirement = models.ForeignKey(
        GraduationRequirementRecord,
        on_delete=models.PROTECT,
        related_name="student_identities",
    )

    def __str__(self) -> str:
        return f"{self.student} - {self.requirement.name}"


class StudentCompletedCourseRecord(models.Model):
    """A course the student has already completed, with semester and credits.

    Used by feasibility check (UC-7) and graduation tracking (UC-6) to
    determine what credits the student already has.
    """

    student = models.ForeignKey(
        StudentRecord,
        on_delete=models.CASCADE,
        related_name="completed_courses",
    )
    course = models.ForeignKey(
        CourseRecord,
        on_delete=models.PROTECT,
        related_name="completed_by_students",
    )
    semester = models.CharField(max_length=16)
    credits_earned = models.PositiveSmallIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["student", "course"],
                name="unique_student_completed_course",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.student} completed {self.course.code}"


class StudentPlannedCourseRecord(models.Model):
    """A course the student plans to take in a future semester.

    Used by UC-7 feasibility check to verify the planned schedule clears
    every required course before the target graduation semester.
    """

    student = models.ForeignKey(
        StudentRecord,
        on_delete=models.CASCADE,
        related_name="planned_courses",
    )
    course = models.ForeignKey(
        CourseRecord,
        on_delete=models.PROTECT,
        related_name="planned_by_students",
    )
    planned_semester = models.CharField(max_length=16)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["student", "course"],
                name="unique_student_planned_course",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.student} plans {self.course.code} in {self.planned_semester}"


class CourseOfferingRecord(models.Model):
    """Historical record of which semesters a course was offered.

    Used by UC-7 feasibility check to detect "course never offered before
    target semester" risks.
    """

    course = models.ForeignKey(
        CourseRecord,
        on_delete=models.CASCADE,
        related_name="graduation_offerings",
    )
    semester = models.CharField(max_length=16)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["course", "semester"],
                name="unique_course_offering_semester",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.course.code} offered in {self.semester}"


class StudentCreditBucketRecord(models.Model):
    student = models.ForeignKey(
        StudentRecord,
        on_delete=models.CASCADE,
        related_name="graduation_credit_buckets",
    )
    code_prefix = models.CharField(max_length=16)
    earned_credits = models.PositiveSmallIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["student", "code_prefix"],
                name="unique_student_credit_bucket",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.student} - {self.code_prefix}: {self.earned_credits}"
