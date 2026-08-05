"""Guards for the confirmation gate in front of the planner 退選 POST.

``移除`` on the planner schedule used to be a client-side view tweak. It now
POSTs ``planner:drop`` and really drops the enrollment, and the freed seat can
be taken immediately — re-enrolling then fails with 409 名額已滿, so a misclick
is not recoverable. Every removal affordance (the floating 移除 button, the
right-click gesture, the Delete key on a focused cell, and the phone day-list
button) funnels into ``removeFromAdded``, so the gate belongs there.

These are source-level guards. Python cannot execute the bundle: it can pin
that the confirmation call exists, that it names the course, and that it sits
before the fetch, but it cannot prove the browser actually blocks the request
when the user cancels. See the module docstring of
``test_planner_bundle_sync.py`` for why both files must be checked.
"""
from __future__ import annotations

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
BUNDLE_PATHS = (
    REPO_ROOT / "static" / "js" / "planner-app.js",
    REPO_ROOT / "static" / "js" / "planner-app.jsx",
)


def _read(bundle_path: Path) -> str:
    """Bundle source with double quotes normalised to single quotes.

    ``planner-app.js`` is the hand-compiled twin of ``planner-app.jsx`` and
    uses double-quoted strings where the JSX source uses single quotes, so
    assertions on JS string literals have to be quote-insensitive.
    """
    return bundle_path.read_text(encoding="utf-8").replace('"', "'")


def _remove_from_added_body(text: str) -> str:
    """Source of the PlannerApp handler that performs the real 退選."""
    start = text.index("function removeFromAdded(c) {")
    end = text.index("const droppingCodes", start)
    return text[start:end]


@pytest.mark.parametrize(
    "bundle_path",
    BUNDLE_PATHS,
    ids=[path.name for path in BUNDLE_PATHS],
)
def test_drop_is_confirmed_before_the_request_is_sent(bundle_path: Path) -> None:
    """A drop must be confirmed before anything is POSTed."""
    body = _remove_from_added_body(_read(bundle_path))

    assert "window.confirm(" in body, (
        f"{bundle_path.name}: removeFromAdded fires an irreversible 退選 with "
        "no confirmation. Gate it with window.confirm, the same idiom the "
        "graduation identity-removal forms use."
    )
    confirm_at = body.index("window.confirm(")
    fetch_at = body.index("fetch(payload.drop_url")
    assert confirm_at < fetch_at, (
        f"{bundle_path.name}: the confirmation must run BEFORE the drop "
        "request is sent, not after."
    )
    saving_at = body.index("'saving'")
    guard_at = body.index("dropStates[c.code] === 'saving'")
    assert guard_at < confirm_at < body.index("'saving'", saving_at + 1), (
        f"{bundle_path.name}: the confirmation must sit between the in-flight "
        "guard and the pending-state write, so cancelling leaves no state "
        "behind and a second prompt cannot open while a drop is in flight."
    )


@pytest.mark.parametrize(
    "bundle_path",
    BUNDLE_PATHS,
    ids=[path.name for path in BUNDLE_PATHS],
)
def test_drop_confirmation_names_the_course(bundle_path: Path) -> None:
    """The prompt must name the course so a misclick is distinguishable."""
    body = _remove_from_added_body(_read(bundle_path))
    confirm_at = body.index("window.confirm(")
    # Fixed window rather than a paren scan: planner-app.js escapes its CJK
    # as \uXXXX and uses full-width parentheses inside the prompt, so there
    # is no reliable ASCII delimiter to close the call on.
    prompt = body[confirm_at:confirm_at + 400]
    assert "${c.name}" in prompt, (
        f"{bundle_path.name}: the confirmation text must interpolate the "
        "course name (${c.name}); a generic prompt does not let the user tell "
        "a misclick from an intended 退選."
    )
    assert "${c.code}" in prompt, (
        f"{bundle_path.name}: the confirmation text must also carry the course "
        "code — several courses share a name across sections."
    )


@pytest.mark.parametrize(
    "bundle_path",
    BUNDLE_PATHS,
    ids=[path.name for path in BUNDLE_PATHS],
)
def test_right_click_does_not_drop_a_course(bundle_path: Path) -> None:
    """Right-click must not be wired to the destructive path.

    A context-menu click is far too easy to fire by accident (two-finger tap
    on a trackpad) for an action that cannot be undone.
    """
    text = _read(bundle_path)
    at = text.index("onContextMenu")
    handler = text[at:at + 200]
    assert "removeCell" not in handler, (
        f"{bundle_path.name}: right-clicking a course block still calls the "
        "removal path. Since 移除 became a real 退選 this gesture must be "
        "non-destructive — let it select the block and surface the 移除 "
        "button instead."
    )


@pytest.mark.parametrize(
    "bundle_path",
    BUNDLE_PATHS,
    ids=[path.name for path in BUNDLE_PATHS],
)
def test_backspace_is_not_bound_to_a_drop(bundle_path: Path) -> None:
    """Backspace is the browser's back gesture; it must not drop a course."""
    text = _read(bundle_path)
    assert "e.key === 'Backspace'" not in text, (
        f"{bundle_path.name}: Backspace on a focused course cell still "
        "triggers removal. Users press Backspace reflexively to go back — it "
        "must not be bound to an irreversible 退選. Delete alone remains, and "
        "it goes through the confirmation."
    )


@pytest.mark.parametrize(
    "bundle_path",
    BUNDLE_PATHS,
    ids=[path.name for path in BUNDLE_PATHS],
)
def test_in_flight_and_error_handling_survive(bundle_path: Path) -> None:
    """The confirmation must not displace the in-flight / error handling."""
    body = _remove_from_added_body(_read(bundle_path))
    assert "dropStates[c.code] === 'saving'" in body
    assert "error:" in body
    assert ".catch(" in body
