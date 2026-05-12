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
