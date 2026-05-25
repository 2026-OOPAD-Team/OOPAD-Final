"""Single source of truth for the current NTNU academic semester.

Every app that needs "what semester are we in" used to define its own
constant: ``apps/teacher/views.py`` had ``_CURRENT_SEMESTER = "113-1"``
(stale autumn 2024), ``apps/graduation/views.py`` had
``CURRENT_SEMESTER = (114, 2)``, ``apps/courses/views.py`` had
``CURRENT_SEMESTER_LABEL = "114 學年度 · 春季學期"``, and
``apps/personalization/views.py:CalendarSyncView`` carried its own
``CURRENT_SEMESTER_START`` ISO date.  When the term rolled over they
drifted independently.

This module collects them.  Update once per semester turnover.

Conventions:
- ``YEAR`` is the ROC academic year (西元 - 1911), e.g. ``114`` for the
  academic year that runs 2025-08 through 2026-07.
- ``TERM`` is ``1`` (autumn), ``2`` (spring) or ``3`` (summer makeup).
- ``CODE`` is the ``"<year>-<term>"`` form used by ``CourseOffering`` /
  ``GradeDistributionRecord`` / ``ReviewRecord.semester`` fields.
- ``LABEL`` is the long-form Chinese display string.
- ``START_MONDAY`` is the ISO ``YYYY-MM-DD`` of the first Monday of
  classes, used by the ICS calendar adapter to anchor recurring events.
"""

from __future__ import annotations

# --- Edit at term rollover ------------------------------------------------

YEAR: int = 114
TERM: int = 2  # 1 = autumn, 2 = spring, 3 = summer

# Monday of week 1 of the above term. NTNU 114-2 (spring 2026) starts
# 2026-02-17. Update at every roll-over.
START_MONDAY: str = "2026-02-17"

# --- Derived constants ---------------------------------------------------

CODE: str = f"{YEAR}-{TERM}"
TUPLE: tuple[int, int] = (YEAR, TERM)

_TERM_LABEL = {
    1: "秋季學期",
    2: "春季學期",
    3: "暑修",
}
LABEL: str = f"{YEAR} 學年度 · {_TERM_LABEL[TERM]}"
