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

import re
from pathlib import Path

_TEMPLATES = Path(__file__).resolve().parents[3] / "templates" / "planner"

_INTERPOLATION_RE = re.compile(r"\$\{([^{}]*)\}")


def _read(name: str) -> str:
    return (_TEMPLATES / name).read_text(encoding="utf-8")


def _simulate_rows_block(src: str) -> str:
    """Slice out the ``rows.innerHTML = reports.map(...)`` callback body.

    Everything the row renderer interpolates lives in here, including the
    ``probDisplay`` / ``note`` locals that are themselves built from
    template literals before being spliced into the row markup.
    """
    start = src.index("rows.innerHTML = reports.map(")
    end = src.index("}).join('');", start)
    return src[start:end]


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


# Every ``${...}`` the simulate row renderer may contain, with the reason
# each one is safe. Anything not listed here is an unreviewed sink and
# fails the guard below, so a new column can't quietly ship raw.
_SIMULATE_ROW_INTERPOLATIONS = {
    # Loop counters / server-side ints — never strings.
    "i % 2 ? 'background: var(--bg-elevated)' : ''",
    "i + 1",
    "r.credits != null ? r.credits : '—'",
    "r.verdict === 'no-data' ? 0 : r.probability_pct",
    "r.probability_pct",
    "r.sample_size",
    # Fixed lookup tables keyed by the view's own verdict enum.
    "band",
    "verdictLabel[r.verdict] || ''",
    # Locals assembled from the two entries above.
    "probDisplay",
    "note",
    # Attacker-controllable text, HTML-escaped at the sink.
    "escapeHtml(r.course_code)",
    "escapeHtml(r.course_name)",
    "escapeHtml(r.annotation || '')",
    # Attacker-controllable text used as a URL path segment: percent-encode
    # first so it stays one segment, then HTML-escape for the attribute.
    "escapeHtml(encodeURIComponent(r.course_code))",
}


def test_simulate_row_interpolations_are_all_reviewed() -> None:
    """Pin EVERY value spliced into ``rows.innerHTML``, not just two.

    ``course_code`` is echoed straight back from ``?course=`` (
    ``SimulateView.get_context_data`` calls ``request.GET.getlist("course")``
    with no validation and ``EnrollmentSimulator.simulate`` reports unknown
    codes verbatim), so the ``<a href="/reviews/${r.course_code}/">`` detail
    link was a *reflected* XSS: ``?course=X"><img src=x onerror=alert(1)>``
    breaks out of the attribute and runs in the victim's session. The two
    field-specific assertions above never noticed because they only cover
    ``course_name`` and ``annotation``.
    """
    block = _simulate_rows_block(_read("simulate.html"))
    found = {expr.strip() for expr in _INTERPOLATION_RE.findall(block)}
    unreviewed = found - _SIMULATE_ROW_INTERPOLATIONS
    assert not unreviewed, (
        "simulate.html interpolates unreviewed value(s) into rows.innerHTML: "
        f"{sorted(unreviewed)}. Escape them at the sink and add them to "
        "_SIMULATE_ROW_INTERPOLATIONS."
    )
    # The detail link specifically must stay encoded + escaped.
    assert "escapeHtml(encodeURIComponent(r.course_code))" in block, (
        "simulate.html detail link must percent-encode and HTML-escape "
        "course_code before building the /reviews/<code>/ href"
    )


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
