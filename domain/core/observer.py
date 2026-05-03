"""Subject / Observer / Event base abstractions for cross-module signaling.

Observer Pattern (GoF). Used by:
  - domain.teacher.SyllabusUpdate (Subject)  -> notifies subscribed students
  - domain.reviews.ReviewFeed   (Subject)    -> notifies feed subscribers (later)
  - domain.planner.TimetablePlanner          -> reacts to syllabus changes (Observer)

Pure Python -- must not import Django or domain.<group>.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class Event:
    """Marker base for all domain events."""


class Observer(ABC):
    """Reacts to events emitted by a Subject."""

    @abstractmethod
    def update(self, event: Event) -> None:
        """Handle an emitted event."""


class Subject:
    """Mixin / base class -- emits events to attached Observers.

    Concrete subjects either inherit Subject or compose one.
    """

    def __init__(self) -> None:
        self._observers: list[Observer] = []

    def attach(self, observer: Observer) -> None:
        if observer not in self._observers:
            self._observers.append(observer)

    def detach(self, observer: Observer) -> None:
        if observer in self._observers:
            self._observers.remove(observer)

    def notify(self, event: Event) -> None:
        for observer in list(self._observers):
            observer.update(event)
