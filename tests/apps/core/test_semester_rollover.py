"""P19 — the current term is configuration, and CI is the rollover alarm.

``apps.core.semester`` used to be three hardcoded constants with no test
pinning them, so nothing noticed once the labelled term ended: enrollment
and 套用方案 rows kept being stamped with a finished term code, the ICS
export anchored on a Monday months in the past, and the UC-7 feasibility
page preselected the ended term as 本學期.

The term deliberately does NOT roll forward on its own. Production
imports ``CourseOffering`` rows per term, and a term that moved before
its offerings landed would make the 當期開課 gate reject every course a
student tries to take — a worse outage than a stale label. So the value
stays an explicit decision; these tests make it an explicit decision that
CI notices when it is overdue.
"""
from __future__ import annotations

import logging
import re
from datetime import date, timedelta
from pathlib import Path

from apps.core import semester

REPO_ROOT = Path(__file__).resolve().parents[3]
ENV_EXAMPLE = REPO_ROOT / ".env.example"

SEMESTER_ENV_VARS = (
    (semester.ENV_CODE, semester.FALLBACK_CODE),
    (semester.ENV_START_MONDAY, semester.FALLBACK_START_MONDAY),
    (semester.ENV_NEXT_TERM_START_MONDAY, semester.FALLBACK_NEXT_TERM_START_MONDAY),
)


def _documented_env_values(text: str, name: str) -> list[str]:
    """Values ``.env.example`` shows for ``name``, commented out or not."""
    return re.findall(rf"^#?\s*{re.escape(name)}=(.*)$", text, flags=re.MULTILINE)


def test_defaults_are_used_when_the_environment_is_silent():
    config = semester.resolve({})

    assert (config.year, config.term) == semester.parse_code(semester.FALLBACK_CODE)
    assert config.start_monday == semester.FALLBACK_START_MONDAY
    assert config.next_term_start_monday == semester.FALLBACK_NEXT_TERM_START_MONDAY


def test_the_environment_can_move_the_term_without_a_code_change():
    config = semester.resolve({
        semester.ENV_CODE: "115-1",
        semester.ENV_START_MONDAY: "2026-09-07",
        semester.ENV_NEXT_TERM_START_MONDAY: "2027-02-22",
    })

    assert (config.year, config.term) == (115, 1)
    assert config.code == "115-1"
    assert config.start_monday == "2026-09-07"
    assert config.next_term_start_monday == "2027-02-22"


def test_a_malformed_term_override_falls_back_and_says_so(caplog):
    with caplog.at_level(logging.ERROR, logger="apps.core.semester"):
        config = semester.resolve({semester.ENV_CODE: "spring"})

    assert config.code == semester.FALLBACK_CODE
    assert semester.ENV_CODE in caplog.text


def test_a_malformed_start_monday_override_falls_back_and_says_so(caplog):
    with caplog.at_level(logging.ERROR, logger="apps.core.semester"):
        config = semester.resolve({semester.ENV_START_MONDAY: "23/02/2026"})

    assert config.start_monday == semester.FALLBACK_START_MONDAY
    assert semester.ENV_START_MONDAY in caplog.text


def test_a_start_monday_outside_the_configured_term_is_reported(caplog):
    """Half a rollover is the dangerous state: term moved, anchor left behind."""
    with caplog.at_level(logging.ERROR, logger="apps.core.semester"):
        config = semester.resolve({
            semester.ENV_CODE: "115-1",
            semester.ENV_START_MONDAY: "2026-02-23",
        })

    # Never silently "corrected" — the operator's value is kept and the
    # mismatch is logged, because guessing which half is right is worse.
    assert config.start_monday == "2026-02-23"
    assert semester.ENV_START_MONDAY in caplog.text


def test_start_monday_must_fall_inside_the_terms_own_window():
    assert semester.start_monday_matches_term(date(2026, 2, 23), 114, 2)
    assert semester.start_monday_matches_term(date(2026, 9, 7), 115, 1)
    # Autumn 115-1 runs 2026-08 through 2027-01, so a spring date is wrong.
    assert not semester.start_monday_matches_term(date(2026, 2, 23), 115, 1)
    assert not semester.start_monday_matches_term(date(2026, 9, 7), 114, 2)


def test_the_shipped_constants_are_internally_consistent():
    """START_MONDAY must move WITH the term, or the ICS export disagrees."""
    assert semester.start_monday_matches_term(
        date.fromisoformat(semester.START_MONDAY), semester.YEAR, semester.TERM,
    )
    assert (
        date.fromisoformat(semester.NEXT_TERM_START_MONDAY)
        > date.fromisoformat(semester.START_MONDAY)
    )


def test_rollover_becomes_overdue_when_the_term_ends_not_when_the_next_starts():
    """The old alarm waited for the next term's first class, which left the
    weeks between two terms green while the configured term was over."""
    next_start = date.fromisoformat(semester.NEXT_TERM_START_MONDAY)
    deadline = semester.rollover_deadline(
        semester.YEAR, semester.TERM, semester.NEXT_TERM_START_MONDAY,
    )

    assert deadline < next_start
    assert not semester.is_rollover_overdue(deadline - timedelta(days=1))
    assert semester.is_rollover_overdue(deadline)
    assert semester.is_rollover_overdue(next_start)
    assert semester.is_rollover_overdue(next_start + timedelta(days=365))


# ---------------------------------------------------------------------------
# The shipped anchors must be NTNU's own calendar (not a week off)
# ---------------------------------------------------------------------------

# First teaching day of each term, from the 學年度行事曆 published by NTNU
# 教務處 (aa.ntnu.edu.tw). NTNU has started on or near 9/1 since academic
# year 110, a week earlier than most Taiwanese universities — which is
# exactly the assumption the repo's old constants got wrong. The ICS
# export anchors every weekly recurring event on this date, so a wrong
# value ships a timetable that is a week off for every student.
OFFICIAL_FIRST_TEACHING_DAY = {
    "114-1": "2025-09-01",
    "114-2": "2026-02-23",
    "115-1": "2026-09-07",
    "115-2": "2027-02-22",
}


def test_the_shipped_start_monday_is_the_terms_official_first_teaching_day():
    official = OFFICIAL_FIRST_TEACHING_DAY[semester.FALLBACK_CODE]

    assert official == semester.FALLBACK_START_MONDAY


def test_the_shipped_next_term_start_is_the_next_terms_official_first_day():
    year, term = semester.parse_code(semester.FALLBACK_CODE)
    next_code = f"{year}-2" if term == 1 else f"{year + 1}-1"
    official = OFFICIAL_FIRST_TEACHING_DAY[next_code]

    assert official == semester.FALLBACK_NEXT_TERM_START_MONDAY


def test_every_shipped_anchor_is_actually_a_monday():
    """2026-02-17 was a Tuesday and nothing noticed for a whole term."""
    for name, value in (
        ("FALLBACK_START_MONDAY", semester.FALLBACK_START_MONDAY),
        ("FALLBACK_NEXT_TERM_START_MONDAY", semester.FALLBACK_NEXT_TERM_START_MONDAY),
    ):
        assert date.fromisoformat(value).weekday() == 0, f"{name}={value} is not a Monday"


def test_a_start_monday_that_is_not_a_monday_is_reported(caplog):
    with caplog.at_level(logging.ERROR, logger="apps.core.semester"):
        config = semester.resolve({
            semester.ENV_CODE: "115-1",
            semester.ENV_START_MONDAY: "2026-09-08",  # a Tuesday
        })

    # Kept verbatim, like every other bad value — but never in silence.
    assert config.start_monday == "2026-09-08"
    assert semester.ENV_START_MONDAY in caplog.text


# ---------------------------------------------------------------------------
# The alarm must not sleep through the gap between two terms
# ---------------------------------------------------------------------------


def test_the_alarm_fires_once_the_configured_term_has_ended():
    """The blind spot: 114-2 ended 2026-07-31, 115-1 starts 2026-09-07.

    Keying the alarm on the NEXT term's first teaching day left those
    five weeks green, while every new enrollment row was being stamped
    with a term that was already over.
    """
    _, last_day = semester.term_window(semester.YEAR, semester.TERM)

    assert not semester.is_rollover_overdue(last_day)
    assert semester.is_rollover_overdue(
        last_day + timedelta(days=semester.ROLLOVER_GRACE_DAYS),
    )
    assert semester.is_rollover_overdue(last_day + timedelta(days=7))


def test_the_grace_period_is_short_enough_to_still_catch_the_gap():
    """A long grace re-opens the very window the alarm exists to close."""
    assert 0 < semester.ROLLOVER_GRACE_DAYS <= 7


def test_the_rollover_deadline_is_the_earlier_of_term_end_and_next_term():
    # 114-2's own window ends 2026-07-31; the next term is over a month
    # away, so the term-end rule is what fires.
    assert semester.rollover_deadline(114, 2, "2026-09-07") == date(2026, 8, 3)
    # A next term that starts before the grace elapses still wins.
    assert semester.rollover_deadline(114, 2, "2026-08-01") == date(2026, 8, 1)


def test_the_reminder_is_actionable():
    """A red CI line nobody can act on is just noise."""
    reminder = semester.rollover_reminder()

    assert semester.CODE in reminder
    assert semester.ENV_CODE in reminder
    assert "docs/deployment.md" in reminder


# ---------------------------------------------------------------------------
# The operator has to be able to FIND these variables
# ---------------------------------------------------------------------------


def test_env_example_documents_every_semester_variable():
    """``.env.example`` is where an operator learns a knob exists.

    It documented the trusted-proxy variable but none of the three the
    term rollover turns on, so somebody configuring a fresh environment
    from it would never learn the term is configurable at all and would
    quietly serve whatever the checked-in fallback happened to be.
    """
    text = ENV_EXAMPLE.read_text(encoding="utf-8")

    for name, _value in SEMESTER_ENV_VARS:
        assert name in text, f"{name} is not documented in .env.example"


def test_env_example_semester_values_match_the_checked_in_fallbacks():
    """A stale example is worse than no example.

    An operator pasting these into a new environment would pin the site
    to whatever term the file was last edited for — which, if it is the
    term that just ended, is the outage the rollover exists to avoid.
    """
    text = ENV_EXAMPLE.read_text(encoding="utf-8")

    for name, expected in SEMESTER_ENV_VARS:
        documented = _documented_env_values(text, name)
        assert documented, f"{name} has no example value in .env.example"
        for value in documented:
            assert value.strip() == expected, (
                f".env.example shows {name}={value.strip()}, but the "
                f"checked-in fallback is {expected}"
            )


def test_the_configured_term_has_not_ended():
    """THE ALARM. Turns CI red once the configured term is over.

    It used to wait for the FOLLOWING term's first teaching day, so a
    finished term stayed green for as long as the gap between the two
    (five weeks between 114-2 and 115-1). Every enrollment row, 本學期
    view and ICS export written in that window carries a term that has
    already ended, which is what this now catches.

    Fixing it is an operator task, not a code edit in isolation: follow
    the Term rollover runbook in docs/deployment.md — import the new
    term's offerings FIRST, then move the term, then re-check. Bumping
    the constants to silence this without the import would make every
    選課 fail the 當期開課 gate.
    """
    assert not semester.is_rollover_overdue(), semester.rollover_reminder()
