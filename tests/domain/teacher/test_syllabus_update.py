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


def test_publish_raises_not_implemented_until_owner_fills() -> None:
    s = SyllabusUpdate()
    with pytest.raises(NotImplementedError, match="UC-19"):
        s.publish(course=None, changes={})


def test_subject_attach_works_on_skeleton() -> None:
    s = SyllabusUpdate()
    listener = _Listener()
    s.attach(listener)
    s.notify(SyllabusChangedEvent(course_code="X", changes={}))
    assert len(listener.events) == 1
