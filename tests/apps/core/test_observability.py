"""Observability foundation (review F19).

Guards three things that made production 500s undiagnosable:

1. A ``LOGGING`` dict routes ``django.request`` ERROR (uncaught-exception
   tracebacks) to a stdout console handler with no ``require_debug_true``
   filter, so ``DEBUG=False`` no longer swallows them.
2. A lightweight ``/healthz/`` endpoint answers 200 without touching the
   heavy login template.
"""
from __future__ import annotations

import logging

import pytest
from django.conf import settings

# ---------------------------------------------------------------- LOGGING

def test_logging_dict_present_with_console_handler() -> None:
    log = settings.LOGGING
    assert isinstance(log, dict)
    console = log["handlers"]["console"]
    assert console["class"] == "logging.StreamHandler"
    # stdout so gunicorn/Railway collect it; crucially NO require_debug_true
    # filter, which is what hid prod tracebacks before.
    assert console.get("stream") == "ext://sys.stdout"
    assert "filters" not in console


def test_root_and_request_loggers_wired() -> None:
    log = settings.LOGGING
    assert "console" in log["root"]["handlers"]
    assert "django.request" in log["loggers"]


def test_django_logger_has_no_own_handlers() -> None:
    # Django's DEFAULT_LOGGING gives ``django`` a require_debug_true console;
    # leaving it in place double-prints every record under DEBUG=True. We
    # override it to no handlers so only the root console emits.
    log = settings.LOGGING
    assert log["loggers"]["django"]["handlers"] == []
    assert log["loggers"]["django"]["propagate"] is True


def test_request_error_visible_without_debug(settings, caplog) -> None:
    # With DEBUG=False an ERROR on django.request must still reach a
    # handler (it propagates to the root console handler). If someone
    # sets propagate=False without an own handler this regresses.
    settings.DEBUG = False
    with caplog.at_level(logging.ERROR):
        logging.getLogger("django.request").error("boom traceback here")
    assert "boom traceback here" in caplog.text


# ---------------------------------------------------------------- healthz

@pytest.mark.django_db
def test_healthz_returns_ok(client) -> None:
    resp = client.get("/healthz/")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


@pytest.mark.django_db
def test_healthz_reports_database_reachable(client) -> None:
    resp = client.get("/healthz/")
    assert resp.json()["database"] == "ok"
