"""F04 second-order stored-XSS regression for the planner templates.

``safe_json_for_script`` stops a review body / course name from breaking
out of the inline ``<script type="application/json">`` payload block, but
it only protects the *transport*. Once the inline JS runs
``JSON.parse`` the original ``<img src=x onerror=…>`` string is restored,
so any sink that assigns that value into ``innerHTML`` re-introduces the
injection. ``edit.html`` and ``simulate.html`` build their schedule grid
and candidate rows with template-literal ``innerHTML`` and must therefore
HTML-escape every untrusted field (course name, teacher, annotation)
before interpolation.

A malicious teacher controls the course name (``request.POST.get('name')``
is stored after only ``.strip()``), so a student who opens
``/planner/edit`` or ``/planner/simulate`` for a plan containing that
course would execute the payload unless these sinks escape.

The guard reads the shipped template source and asserts the dangerous
fields are wrapped in ``escapeHtml(...)`` rather than interpolated raw.
"""
from __future__ import annotations

from pathlib import Path

_TEMPLATES = Path(__file__).resolve().parents[3] / "templates" / "planner"


def _read(name: str) -> str:
    return (_TEMPLATES / name).read_text(encoding="utf-8")


def test_edit_template_escapes_untrusted_innerhtml_sinks() -> None:
    src = _read("edit.html")
    # An escapeHtml helper must exist in the inline script scope.
    assert "escapeHtml" in src
    # The raw (unescaped) interpolations that fed innerHTML must be gone.
    assert "${cell.course.name}" not in src
    assert "${cell.course.teacher}" not in src
    assert "${c.name}" not in src
    # And the escaped forms must be present.
    assert "escapeHtml(cell.course.name)" in src
    assert "escapeHtml(cell.course.teacher)" in src
    assert "escapeHtml(c.name)" in src


def test_simulate_template_escapes_untrusted_innerhtml_sinks() -> None:
    src = _read("simulate.html")
    assert "escapeHtml" in src
    # course_name interpolated into text and annotation into a title
    # attribute — both are attacker-controllable.
    assert "${r.course_name}" not in src
    assert "${r.annotation || ''}" not in src
    assert "escapeHtml(r.course_name)" in src
    assert "escapeHtml(r.annotation" in src


def test_empty_slots_template_escapes_occupied_cell_fields() -> None:
    """EmptySlotsView renders enrolled courses into the timetable grid.

    ``occupied.name`` (= ``course.name``) and ``occupied.code`` come from
    teacher-controlled input and are restored verbatim by ``JSON.parse``.
    The grid cell built at the top of the IIFE assigns them into
    ``grid-body.innerHTML``, so both must be HTML-escaped. Before the fix
    the ``escapeHtml`` helper was defined only inside the recommendation
    ``else`` block, out of scope for the grid loop, so these two fields
    were interpolated raw — a stored XSS.
    """
    src = _read("empty_slots.html")
    assert "escapeHtml" in src
    # The raw interpolations that fed grid-body.innerHTML must be gone.
    assert "${occupied.name}" not in src
    assert "${occupied.code}" not in src
    # And the escaped forms must be present.
    assert "escapeHtml(occupied.name)" in src
    assert "escapeHtml(occupied.code)" in src
