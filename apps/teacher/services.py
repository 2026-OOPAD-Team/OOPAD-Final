"""ORM-side wiring for Group H — observers + helpers.

This module exists so the Observer pattern around UC-19's
``SyllabusUpdate`` has a real production listener, not just the
test-doubles in ``tests/domain/core/test_observer.py``. The view
constructs a ``SyllabusUpdate`` Subject, attaches a
``DjangoAnnouncementObserver``, and calls ``publish()``; the Observer's
``update`` method writes the ``SyllabusAnnouncementRecord`` row, which
is what ``apps.core.views.NotificationsView`` reads back to render the
student-facing notification feed.

Pre-refactor, the view wrote the announcement row directly *after*
publishing the (observerless) event, so the pattern was decorative —
no production listener was attached. Routing the write through an
Observer subclass keeps the pattern honest and makes the connection
end-to-end testable without touching the view.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from apps.core.models import CourseRecord, SyllabusAnnouncementRecord
from domain.core.observer import Event, Observer
from domain.teacher.syllabus_update import SyllabusChangedEvent


@dataclass
class DjangoAnnouncementObserver(Observer):
    """Persists a ``SyllabusAnnouncementRecord`` for every emitted event.

    Args:
        notify_target: ``SyllabusAnnouncementRecord.notify_target`` value to
            stamp on every persisted row (default ``"enrolled"``).
        channels: list of opaque channel identifiers — copied onto each row
            so the front-end can colour the notification icon by source
            (mail / push / in-app banner).
    """

    notify_target: str = "enrolled"
    channels: Iterable[str] = field(default_factory=list)
    # Rows written by the most recent ``update`` call. Handy for tests
    # that want to assert the side-effect happened without hitting the
    # DB twice. Production callers ignore it.
    last_written: list[SyllabusAnnouncementRecord] = field(default_factory=list)

    def update(self, event: Event) -> None:
        if not isinstance(event, SyllabusChangedEvent):
            return
        try:
            course_record = CourseRecord.objects.get(code=event.course_code)
        except CourseRecord.DoesNotExist:
            # Course was deleted between the teacher composing the
            # update and the observer firing — drop silently rather
            # than crash the publish() chain. A real production system
            # would emit a structured log here.
            return
        row = SyllabusAnnouncementRecord.objects.create(
            course=course_record,
            change_type=str(event.changes.get("change_type", "")),
            content=str(event.changes.get("content", "")),
            channels=list(event.changes.get("channels") or self.channels),
            notify_target=self.notify_target,
            published=True,
        )
        self.last_written.append(row)
