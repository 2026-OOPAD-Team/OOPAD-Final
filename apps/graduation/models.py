from django.db import models

from apps.core.models import StudentRecord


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
