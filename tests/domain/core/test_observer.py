"""Tests for Subject/Observer base abstractions (domain/core/observer.py)."""
from dataclasses import dataclass

from domain.core.observer import Event, Observer, Subject


@dataclass(frozen=True)
class _Greeting(Event):
    msg: str


class _Recorder(Observer):
    def __init__(self) -> None:
        self.received: list[Event] = []

    def update(self, event: Event) -> None:
        self.received.append(event)


class _Speaker(Subject):
    def say(self, msg: str) -> None:
        self.notify(_Greeting(msg=msg))


def test_attach_then_notify_delivers_event() -> None:
    speaker = _Speaker()
    recorder = _Recorder()
    speaker.attach(recorder)

    speaker.say("hi")

    assert len(recorder.received) == 1
    assert recorder.received[0].msg == "hi"  # type: ignore[attr-defined]


def test_detach_stops_delivery() -> None:
    speaker = _Speaker()
    recorder = _Recorder()
    speaker.attach(recorder)
    speaker.detach(recorder)

    speaker.say("hi")

    assert recorder.received == []


def test_attach_same_observer_twice_only_delivers_once() -> None:
    speaker = _Speaker()
    recorder = _Recorder()
    speaker.attach(recorder)
    speaker.attach(recorder)

    speaker.say("hi")

    assert len(recorder.received) == 1


def test_multiple_observers_each_get_event() -> None:
    speaker = _Speaker()
    a, b = _Recorder(), _Recorder()
    speaker.attach(a)
    speaker.attach(b)

    speaker.say("hello")

    assert len(a.received) == 1
    assert len(b.received) == 1
