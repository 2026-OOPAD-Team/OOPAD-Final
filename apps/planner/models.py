"""Persistence layer for planner aggregates.

UC-3 generates ``TimetableVersion`` objects in memory; this ORM table
captures them so:
  - UC-4 / UC-5 can compare and undo across requests / sessions
  - UC-16 Google Calendar sync has a stable handle (``version_id``) to
    push to the external service

The domain root remains ``domain.planner.timetable_version.TimetableVersion``
— this record is the persistence shadow, populated via
``apps.planner.services``.
"""
from django.db import models

from apps.core.models import StudentRecord


class TimetableVersionRecord(models.Model):
    """One saved TimetableVersion per (student, version_id)."""

    student = models.ForeignKey(
        StudentRecord,
        on_delete=models.CASCADE,
        related_name="timetable_versions",
    )
    version_id = models.CharField(max_length=64)
    name = models.CharField(max_length=64, blank=True)
    semester = models.CharField(max_length=16, blank=True)
    course_codes = models.JSONField(default=list, blank=True)
    is_active = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["student", "version_id"],
                name="unique_student_version_id",
            ),
        ]
        ordering = ["-updated_at"]

    def __str__(self) -> str:
        marker = " ★" if self.is_active else ""
        return f"{self.student.student_id} {self.version_id}{marker}"


class FuturePlanRecord(models.Model):
    """UC-9 user-saved four-year course plan.

    One row per student; the plan itself lives as JSON because it is a
    sparse mapping of (semester_key -> ordered course code list) and we
    never query inside it. Updated atomically on every save.

    Semester keys are the integer-string indices "0".."7" that match the
    ``FuturePlannerView`` semester labels 大一上 (0) ... 大四下 (7), so
    the front-end and the persisted plan share the same key space the
    template already renders.
    """

    student = models.OneToOneField(
        StudentRecord,
        on_delete=models.CASCADE,
        related_name="future_plan",
    )
    plan = models.JSONField(default=dict, blank=True)
    # plan shape: {"4": ["CSIE3220", "MATH2010"], "5": [...], ...}
    # Keys are semester indices ("0".."7"); values are ordered course
    # code lists.
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"FuturePlan({self.student.student_id})"
