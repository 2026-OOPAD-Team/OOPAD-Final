"""Regression tests for inline JS bugs caught during prod button verification.

These pin three contracts in template source files. Going through the
Django rendering layer for these would require seeding an authenticated
student with enrollments just to exercise an inline `<script>` literal,
so the assertions read the template files directly. The tests fail loud
if a future edit regresses the same shape mismatch / comment leakage /
icon-init race that prod verification flagged.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
SEARCH_TEMPLATE = REPO_ROOT / "templates" / "courses" / "search.html"
COURSE_DETAIL_TEMPLATE = REPO_ROOT / "templates" / "reviews" / "course_detail.html"
HOME_TEMPLATE = REPO_ROOT / "templates" / "courses" / "home.html"
TIMESLOT_GRID_JS = REPO_ROOT / "static" / "js" / "timeslot-grid.js"


def test_search_existing_slots_are_per_course_with_day_offset() -> None:
    """``existingSlots`` in search.html must build ONE entry per course-slot,
    each carrying its own course label, with a 0-based day and ``p`` as an
    array. Two contracts pinned here (tester feedback):

      * per-course labels — the earlier per-day bucket kept only the first
        course's name for the whole day, so a second course on the same day
        lost its label and the first course's name smeared across the row.
      * day off-by-one — course_to_dict emits a 1-based day but the grid
        keys cells by the 0-based column index, so the overlay must
        subtract 1 (``s.d - 1``) to land on the right column.

    ``p`` stays an array so ``TimeSlotGrid``'s ``s.p.forEach`` (guarded by
    ``Array.isArray``) never throws and aborts the chip / sort / grid init.
    """
    source = SEARCH_TEMPLATE.read_text(encoding="utf-8")

    assert "d: s.d - 1, p: [String(s.p)], label: c.name" in source, (
        "search.html existingSlots must map each course-slot to "
        "{ d: s.d - 1, p: [String(s.p)], label: c.name }"
    )

    # The previous per-day bucket (which collapsed labels) must not regress.
    assert "byDay[s.d]" not in source, (
        "search.html still has the per-day bucket that loses non-first "
        "course labels on a shared day"
    )


def test_timeslot_grid_tolerates_scalar_period() -> None:
    """``expandSlots`` must normalise ``s.p`` to an array before iterating
    so a stray caller that passes a single period doesn't blow up the
    grid and abort whatever inline init runs after it."""
    source = TIMESLOT_GRID_JS.read_text(encoding="utf-8")
    assert "Array.isArray(s.p) ? s.p : [s.p]" in source, (
        "timeslot-grid.js expandSlots must normalise s.p to an array"
    )


def test_course_detail_has_no_leaking_django_comments() -> None:
    """The two multi-line ``{# ... #}`` blocks introduced in PR #70
    leaked into the rendered HTML because ``{# #}`` is single-line only.
    The fix swaps them for proper ``{% comment %}`` blocks. This test
    asserts neither the leak signature nor the engineering text leaks
    back into the template body."""
    source = COURSE_DETAIL_TEMPLATE.read_text(encoding="utf-8")

    # Look for any ``{#`` that doesn't close on the same line — that's the
    # exact failure mode that surfaced as visible text.
    for lineno, line in enumerate(source.splitlines(), start=1):
        if "{#" in line and "#}" not in line:
            raise AssertionError(
                f"course_detail.html line {lineno} opens a Django comment "
                f"with {{# but doesn't close it on the same line. Use "
                f"{{% comment %}} ... {{% endcomment %}} for multi-line "
                f"comments. Offending line: {line.strip()!r}"
            )

    # And the explainer prose must not appear outside a comment block.
    # Pull the visible (non-comment) body and grep for the leak markers.
    no_block_comments = re.sub(
        r"\{%\s*comment\s*%\}.*?\{%\s*endcomment\s*%\}",
        "",
        source,
        flags=re.DOTALL,
    )
    no_inline_comments = re.sub(r"\{#.*?#\}", "", no_block_comments)
    leak_markers = [
        "GradeDistributionRecord",
        "slot_request_pairs loop",
        "json_script filter",
    ]
    for marker in leak_markers:
        assert marker not in no_inline_comments, (
            f"course_detail.html leaks engineering note text {marker!r} "
            f"into the rendered body — wrap the comment in "
            f"{{% comment %}} ... {{% endcomment %}}."
        )


def test_home_template_uses_domcontentloaded_guard_for_icons() -> None:
    """The home page inline icon init must defer to DOMContentLoaded
    when the document is still loading and must short-circuit when
    ``window.icon`` isn't on the page yet, so it never throws
    ``window.icon is not a function`` into the console."""
    source = HOME_TEMPLATE.read_text(encoding="utf-8")
    assert "typeof window.icon !== 'function'" in source, (
        "home.html inline script must guard against window.icon missing"
    )
    assert "DOMContentLoaded" in source, (
        "home.html inline script must wait for DOMContentLoaded when the "
        "document is still loading"
    )
    assert "document.readyState === 'loading'" in source, (
        "home.html inline script must branch on document.readyState"
    )
