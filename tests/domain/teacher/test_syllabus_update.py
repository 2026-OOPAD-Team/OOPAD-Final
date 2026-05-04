"""Tests for SyllabusUpdate (Subject)."""
import pytest

from domain.core.observer import Event, Observer
from domain.teacher.syllabus_update import SyllabusChangedEvent, SyllabusUpdate


class _Listener(Observer):
    def __init__(self) -> None:
        self.events: list[Event] = []

    def update(self, event: Event) -> None:
        self.events.append(event)


def test_syllabus_changed_event_is_event_subclass() -> None:
    e = SyllabusChangedEvent(course_code="CSIE2030", changes={"grading": "more participation"})
    assert isinstance(e, Event)


def test_publish_notifies_attached_students() -> None:
    s = SyllabusUpdate()
    listener = _Listener()
    s.attach(listener)

    course = type("DummyCourse", (), {"code": "CSIE3140"})()

    s.publish(
        course=course,
        changes={
            "grading": "期中 30%，期末 40%，專題 30%",
        },
    )

    assert len(listener.events) == 1
    event = listener.events[0]
    assert isinstance(event, SyllabusChangedEvent)
    assert event.course_code == "CSIE3140"
    assert event.changes == {
        "grading": "期中 30%，期末 40%，專題 30%",
    }

def test_publish_allows_no_attached_students() -> None:
    s = SyllabusUpdate()
    course = type("DummyCourse", (), {"code": "CSIE3140"})()

    s.publish(
        course=course,
        changes={
            "material": "教材改為 Clean Architecture 第 1-3 章",
        },
    )
    
def test_publish_raises_error_when_changes_empty() -> None:
    s = SyllabusUpdate()
    course = type("DummyCourse", (), {"code": "CSIE3140"})()

    with pytest.raises(ValueError):
        s.publish(course=course, changes={})

def test_subject_attach_works_on_skeleton() -> None:
    s = SyllabusUpdate()
    listener = _Listener()
    s.attach(listener)
    s.notify(SyllabusChangedEvent(course_code="X", changes={}))
    assert len(listener.events) == 1
