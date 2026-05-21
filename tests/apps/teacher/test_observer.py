"""Production Observer wiring for the SyllabusUpdate Subject.

The audit flagged that UC-19's Observer pattern had no real production
listener — only the test doubles in ``tests/domain/core/test_observer.py``
verified the abstract pattern. This module pins the new
``DjangoAnnouncementObserver`` that turns the pattern from decorative
into load-bearing.
"""
from __future__ import annotations

import pytest

from apps.core.models import (
    CourseRecord,
    SyllabusAnnouncementRecord,
    TeacherRecord,
)
from apps.teacher.services import DjangoAnnouncementObserver
from domain.core.observer import Event
from domain.teacher.syllabus_update import SyllabusUpdate

pytestmark = pytest.mark.django_db


def _seed_course(code: str = "CSIE2110") -> CourseRecord:
    teacher = TeacherRecord.objects.create(
        name="林教授", email="lin@ntnu.edu.tw",
        department="CSIE", title="教授",
    )
    return CourseRecord.objects.create(
        code=code, name="資料結構", credits=3,
        teacher=teacher, category="required",
        timeslots=[{"day": 1, "period": 3}], capacity=40,
    )


def test_publish_writes_announcement_via_observer() -> None:
    course = _seed_course()
    subject = SyllabusUpdate()
    observer = DjangoAnnouncementObserver(notify_target="enrolled")
    subject.attach(observer)
    subject.publish(
        course=type("C", (), {"code": course.code})(),
        changes={
            "change_type": "syllabus_change",
            "content": "期末專題 20% → 30%",
            "channels": ["mail", "in_app"],
        },
    )
    rows = SyllabusAnnouncementRecord.objects.filter(course=course)
    assert rows.count() == 1
    row = rows.first()
    assert row.change_type == "syllabus_change"
    assert row.content == "期末專題 20% → 30%"
    assert row.channels == ["mail", "in_app"]
    assert row.notify_target == "enrolled"
    # The observer keeps the row reference for tests / debug — should
    # match what we just queried back.
    assert observer.last_written[0].pk == row.pk


def test_observer_ignores_non_syllabus_events() -> None:
    """Unrelated events flowing through the Subject must not write a row."""
    _seed_course()
    subject = SyllabusUpdate()
    observer = DjangoAnnouncementObserver()
    subject.attach(observer)
    # Manually fire an Event base — DjangoAnnouncementObserver's update
    # has an early isinstance check so this should be a no-op.
    subject.notify(Event())
    assert SyllabusAnnouncementRecord.objects.count() == 0


def test_observer_swallows_missing_course_silently() -> None:
    """Course deletion between compose-time and observer-time → drop."""
    subject = SyllabusUpdate()
    observer = DjangoAnnouncementObserver()
    subject.attach(observer)
    subject.publish(
        course=type("C", (), {"code": "DOES-NOT-EXIST"})(),
        changes={"change_type": "syllabus_change", "content": "x"},
    )
    assert SyllabusAnnouncementRecord.objects.count() == 0
    assert observer.last_written == []
