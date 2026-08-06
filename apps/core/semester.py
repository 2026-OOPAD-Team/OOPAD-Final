"""Single source of truth for the current NTNU academic semester.

Every app that needs "what semester are we in" used to define its own
constant: ``apps/teacher/views.py`` had ``_CURRENT_SEMESTER = "113-1"``
(stale autumn 2024), ``apps/graduation/views.py`` had
``CURRENT_SEMESTER = (114, 2)``, ``apps/courses/views.py`` had
``CURRENT_SEMESTER_LABEL = "114 學年度 · 春季學期"``, and
``apps/personalization/views.py:CalendarSyncView`` carried its own
``CURRENT_SEMESTER_START`` ISO date.  When the term rolled over they
drifted independently.

This module collects them.  The values below are the checked-in
fallback; production may override them through the environment
(``NTNU_CURRENT_SEMESTER`` / ``NTNU_SEMESTER_START_MONDAY`` /
``NTNU_NEXT_TERM_START_MONDAY``) so a term can be moved without a code
deploy.

The term is deliberately NOT derived from today's date.  Offerings are
imported into ``core.CourseOffering`` one term at a time; if the current
term rolled forward on its own before the import landed, the 當期開課
gate in ``EnrollView._eligibility_gate`` would reject every course a
student tried to take.  Rolling the term is an operator action with a
prescribed order of operations — see the Term rollover runbook in
``docs/deployment.md``.  ``is_rollover_overdue`` is how CI reminds
whoever forgot; ``tests/apps/core/test_semester_rollover.py`` asserts on
it.

Conventions:
- ``YEAR`` is the ROC academic year (西元 - 1911), e.g. ``114`` for the
  academic year that runs 2025-08 through 2026-07.
- ``TERM`` is ``1`` (autumn), ``2`` (spring) or ``3`` (summer makeup).
- ``CODE`` is the ``"<year>-<term>"`` form used by ``CourseOffering`` /
  ``GradeDistributionRecord`` / ``ReviewRecord.semester`` fields.
- ``LABEL`` is the long-form Chinese display string.
- ``START_MONDAY`` is the ISO ``YYYY-MM-DD`` of the first Monday of
  classes, used by the ICS calendar adapter to anchor recurring events.
  It must move WITH the term: an anchor left behind in the previous term
  makes the calendar export disagree with every other page, so it is
  checked against the term's own window here and in the tests.
- ``NEXT_TERM_START_MONDAY`` is the ISO date the FOLLOWING term's classes
  begin. It is the LATEST this configuration may survive; the actual
  rollover deadline is ``rollover_deadline()``, which fires as soon as
  the configured term's own calendar window has closed.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from datetime import date, timedelta
from typing import NamedTuple

logger = logging.getLogger(__name__)

# --- Edit at term rollover ------------------------------------------------

# ROC academic year and term, ``"<year>-<term>"``.
FALLBACK_CODE: str = "115-1"

# Monday of week 1 of the above term, from the 學年度行事曆 published by
# NTNU 教務處 (aa.ntnu.edu.tw): 115-1 first teaching day = 2026-09-07
# (115 學年度行事曆, 本校第391次行政會議通過, 9/7「上課開始」).
# Update at every roll-over. NTNU starts on or near 9/1 (and the matching
# February Monday), roughly a week earlier than most Taiwanese
# universities; every anchor in this repo used to be that week late,
# which put every exported ICS timetable a week off.
FALLBACK_START_MONDAY: str = "2026-09-07"

# First teaching day of the term AFTER the one configured above (NTNU
# 115-2, spring 2027, official first teaching day 2027-02-22). Past this
# date the configuration is not merely finished but superseded.
FALLBACK_NEXT_TERM_START_MONDAY: str = "2027-02-22"

# Days of slack after the configured term's last calendar day before the
# rollover alarm fires. Three days carries a term that ends on a Friday
# (114-2 ended Friday 2026-07-31) to the operator's next working Monday,
# so the check does not cry wolf on the closing day; anything longer
# re-opens the multi-week blind spot the alarm exists to close.
ROLLOVER_GRACE_DAYS: int = 3

# --- Environment overrides ------------------------------------------------

ENV_CODE = "NTNU_CURRENT_SEMESTER"
ENV_START_MONDAY = "NTNU_SEMESTER_START_MONDAY"
ENV_NEXT_TERM_START_MONDAY = "NTNU_NEXT_TERM_START_MONDAY"


class SemesterConfig(NamedTuple):
    """The resolved term configuration for one environment."""

    year: int
    term: int
    start_monday: str
    next_term_start_monday: str

    @property
    def code(self) -> str:
        return f"{self.year}-{self.term}"


def parse_code(code: str) -> tuple[int, int]:
    """``"114-2"`` -> ``(114, 2)``. Raises ``ValueError`` on anything else."""
    year_text, separator, term_text = code.strip().partition("-")
    if not separator:
        raise ValueError(f"semester code must look like 114-2, got {code!r}")
    year, term = int(year_text), int(term_text)
    if year < 1 or term not in (1, 2, 3):
        raise ValueError(f"semester code out of range: {code!r}")
    return year, term


def term_window(year: int, term: int) -> tuple[date, date]:
    """First and last calendar day the ROC academic term ``(year, term)`` spans.

    Academic year ``Y`` runs August of ``Y + 1911`` through July of
    ``Y + 1912``; term 1 is the autumn half, term 2 the spring half and
    term 3 the summer makeup session that sits on the tail of the year.
    """
    autumn_year = year + 1911
    spring_year = year + 1912
    if term == 1:
        return date(autumn_year, 8, 1), date(spring_year, 1, 31)
    if term == 2:
        return date(spring_year, 2, 1), date(spring_year, 7, 31)
    return date(spring_year, 7, 1), date(spring_year, 8, 31)


def start_monday_matches_term(start: date, year: int, term: int) -> bool:
    """True when ``start`` falls inside ``(year, term)``'s own calendar window."""
    first, last = term_window(year, term)
    return first <= start <= last


def _resolve_code(env: Mapping[str, str]) -> tuple[int, int]:
    raw = (env.get(ENV_CODE) or "").strip()
    if not raw:
        return parse_code(FALLBACK_CODE)
    try:
        return parse_code(raw)
    except ValueError as exc:
        logger.error(
            "%s=%r is not a valid semester code (%s); falling back to %s",
            ENV_CODE, raw, exc, FALLBACK_CODE,
        )
        return parse_code(FALLBACK_CODE)


def _resolve_iso_date(env: Mapping[str, str], name: str, fallback: str) -> str:
    raw = (env.get(name) or "").strip()
    if not raw:
        return fallback
    try:
        date.fromisoformat(raw)
    except ValueError as exc:
        logger.error(
            "%s=%r is not an ISO YYYY-MM-DD date (%s); falling back to %s",
            name, raw, exc, fallback,
        )
        return fallback
    return raw


def resolve(env: Mapping[str, str]) -> SemesterConfig:
    """Build the term configuration from ``env``, falling back per value.

    Nothing is silently repaired. A malformed value falls back to the
    checked-in constant with an ERROR line naming the variable, and a
    half-done rollover (term moved, anchor left behind) is kept verbatim
    and reported — guessing which half the operator meant would be worse
    than a loud, wrong-looking calendar.
    """
    year, term = _resolve_code(env)
    start_monday = _resolve_iso_date(env, ENV_START_MONDAY, FALLBACK_START_MONDAY)
    next_start = _resolve_iso_date(
        env, ENV_NEXT_TERM_START_MONDAY, FALLBACK_NEXT_TERM_START_MONDAY,
    )
    start = date.fromisoformat(start_monday)
    if not start_monday_matches_term(start, year, term):
        logger.error(
            "%s=%s does not fall inside term %s-%s; the ICS calendar export "
            "will disagree with every other page until both move together",
            ENV_START_MONDAY, start_monday, year, term,
        )
    if start.weekday() != 0:
        # The checked-in anchor was 2026-02-17, a Tuesday, for a whole
        # term. Recurring ICS events are generated from this date, so a
        # non-Monday shifts every exported class by the same offset.
        logger.error(
            "%s=%s is a %s, not a Monday; the ICS export anchors week 1 on "
            "it, so every recurring event lands on the wrong weekday",
            ENV_START_MONDAY, start_monday, start.strftime("%A"),
        )
    return SemesterConfig(
        year=year,
        term=term,
        start_monday=start_monday,
        next_term_start_monday=next_start,
    )


_CONFIG = resolve(os.environ)

# --- Derived constants ---------------------------------------------------

YEAR: int = _CONFIG.year
TERM: int = _CONFIG.term  # 1 = autumn, 2 = spring, 3 = summer
START_MONDAY: str = _CONFIG.start_monday
NEXT_TERM_START_MONDAY: str = _CONFIG.next_term_start_monday

CODE: str = _CONFIG.code
TUPLE: tuple[int, int] = (YEAR, TERM)

_TERM_LABEL = {
    1: "秋季學期",
    2: "春季學期",
    3: "暑修",
}
LABEL: str = f"{YEAR} 學年度 · {_TERM_LABEL[TERM]}"


def rollover_deadline(
    year: int, term: int, next_term_start_monday: str,
) -> date:
    """The day the configured term's rollover becomes overdue.

    Whichever comes FIRST: ``ROLLOVER_GRACE_DAYS`` after the term's own
    last calendar day, or the next term's first teaching day.

    The alarm used to key on the next term's first teaching day alone,
    which left the gap between two terms invisible: 114-2 ended
    2026-07-31 and 115-1 begins 2026-09-07, so for five weeks CI stayed
    green while every new enrollment row, every 本學期 view and the ICS
    export were stamped with a term that was already over. A term that
    has ended is exactly as wrong as a term that has been superseded, so
    the earlier of the two dates is the deadline.
    """
    _, last_day = term_window(year, term)
    return min(
        last_day + timedelta(days=ROLLOVER_GRACE_DAYS),
        date.fromisoformat(next_term_start_monday),
    )


def is_rollover_overdue(today: date | None = None) -> bool:
    """True once the configured term has ended (plus a few days' slack)."""
    reference = today if today is not None else date.today()
    return reference >= rollover_deadline(YEAR, TERM, NEXT_TERM_START_MONDAY)


def rollover_reminder() -> str:
    """The operator-facing message CI prints when the rollover is overdue."""
    _, last_day = term_window(YEAR, TERM)
    deadline = rollover_deadline(YEAR, TERM, NEXT_TERM_START_MONDAY)
    return (
        f"目前設定的學期是 {CODE}（開學日 {START_MONDAY}），"
        f"但這個學期已於 {last_day.isoformat()} 結束，"
        f"下一學期自 {NEXT_TERM_START_MONDAY} 起開始上課；"
        f"自 {deadline.isoformat()} 起這項檢查就會失敗。"
        f" Follow the Term rollover runbook in docs/deployment.md: import the "
        f"new term's CourseOffering rows FIRST, then move {ENV_CODE} / "
        f"{ENV_START_MONDAY} / {ENV_NEXT_TERM_START_MONDAY} (and the "
        f"fallbacks in apps/core/semester.py) together."
    )
