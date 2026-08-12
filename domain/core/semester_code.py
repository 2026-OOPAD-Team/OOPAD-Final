"""The ROC ``<year>-<term>`` semester code, as a format.

Every feature that stores a semester agrees on this shape:
``apps.core.semester.CODE``, ``CourseOffering``, ``ReviewRecord.semester``
and the planner's 修課紀錄 editor. It lives in ``domain.core`` because it
belongs to no single feature — the planner used to import it from
``domain.reviews.course_rating``, which made transcript validation depend
on the reviews domain for a convention neither owns.

Django-free, per the import-linter contract: it is a string and a
compiled pattern, nothing else.

``[0-9]`` rather than ``\\d``: ``\\d`` is Unicode-aware, so "１１３-1"
(full-width) and "١١٣-1" (Arabic-Indic) matched and were then stored as
semesters that never compare equal to ``apps.core.semester.CODE`` — and,
on the reviews side, gave one author an unbounded supply of "different"
semesters to spam a course with. ``\\Z`` rather than ``$`` for the same
reason: ``$`` also matches just before a trailing newline, so "113-1\\n"
slipped through.
"""
from __future__ import annotations

import re

SEMESTER_PATTERN = r"\A[0-9]{3}-[1-3]\Z"
SEMESTER_RE = re.compile(SEMESTER_PATTERN)
