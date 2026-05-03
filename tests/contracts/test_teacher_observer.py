"""Cross-group contract: SyllabusUpdate (teacher) <-> Student (observer).

Locks: a Subject's notify() must deliver SyllabusChangedEvent to all
attached observers.
"""
from __future__ import annotations

from domain.core.observer import Event, Observer
from domain.teacher.syllabus_update import SyllabusChangedEvent, SyllabusUpdate


class _StudentNotifier(Observer):
    """Test-double observer that records every event it receives."""

    def __init__(self) -> None:
        self.events: list[Event] = []

    def update(self, event: Event) -> None:
        self.events.append(event)


def test_syllabus_changed_event_reaches_attached_observer() -> None:
    subject = SyllabusUpdate()
    observer = _StudentNotifier()
    subject.attach(observer)

    subject.notify(SyllabusChangedEvent(course_code="CSIE2030", changes={"grading": "X"}))

    assert len(observer.events) == 1
    e = observer.events[0]
    assert isinstance(e, SyllabusChangedEvent)
    assert e.course_code == "CSIE2030"


def test_detached_observer_does_not_receive_event() -> None:
    subject = SyllabusUpdate()
    observer = _StudentNotifier()
    subject.attach(observer)
    subject.detach(observer)

    subject.notify(SyllabusChangedEvent(course_code="X", changes={}))

    assert observer.events == []


def test_event_subclasses_must_carry_course_code() -> None:
    """Contract: any SyllabusChangedEvent must expose ``course_code``."""
    e = SyllabusChangedEvent(course_code="X", changes={})
    assert hasattr(e, "course_code")
