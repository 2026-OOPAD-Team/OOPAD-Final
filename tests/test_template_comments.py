"""Guard rail for Django template comments.

Django's single-line ``{# ... #}`` syntax does NOT span multiple lines.
A block like ::

    {# first line
       second line #}

renders the entire span as plain text — leaking engineering notes onto
the live page. PR #71 caught three instances in ``course_detail.html``;
the follow-up swept every template under ``templates/`` and converted
them to ``{% comment %}...{% endcomment %}`` blocks.

This test enforces the convention going forward so a stray multi-line
``{#`` opener can't slip back in unnoticed.
"""
from __future__ import annotations

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = REPO_ROOT / "templates"


def _multiline_comment_offenders() -> list[tuple[Path, int]]:
    """Return (template_path, line_number) for every unclosed ``{#``.

    A comment is "unclosed" if the same line that opens ``{#`` does not
    also contain the closing ``#}``. Those are the ones Django emits as
    plain text.
    """
    offenders: list[tuple[Path, int]] = []
    for path in TEMPLATES_DIR.rglob("*.html"):
        text = path.read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), start=1):
            if "{#" in line and "#}" not in line:
                offenders.append((path, lineno))
    return offenders


def test_no_unclosed_django_comment_openers_in_templates() -> None:
    """Every ``{#`` in every template must close on the same line.

    Multi-line engineering notes belong in ``{% comment %} ... {% endcomment %}``.
    See PR #71 for the original three-template bug; the page sweep that
    followed retired the pattern across the codebase.
    """
    offenders = _multiline_comment_offenders()
    if offenders:
        rel = [
            f"{p.relative_to(REPO_ROOT).as_posix()}:{ln}"
            for p, ln in offenders
        ]
        pytest.fail(
            "Unclosed single-line `{# ... #}` openers detected — Django "
            "renders these as plain text on the page. Convert them to "
            "`{% comment %} ... {% endcomment %}` blocks. Offenders:\n"
            + "\n".join(rel)
        )
