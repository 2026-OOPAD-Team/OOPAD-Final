"""Pairing guard for the planner React bundle.

``static/js/planner-app.js`` is the hand-compiled (React.createElement,
escaped-CJK) twin of ``static/js/planner-app.jsx``. There is NO build
script — the pair is maintained by hand, so every behavioral change must
land in BOTH files. The commit history shows what happens otherwise:
commit fbb1758 added the mobile work (useIsNarrow, DayScheduleList,
tap-to-remove overlay, narrowLegible) to the .js only, and commit
77a5d51 (#108) then regenerated the .js from the stale .jsx, clobbering
all of that work (-241 lines).

This test pins a marker set that must be present in EACH file, so a
one-sided edit (or a regeneration from a stale source) fails loudly
instead of silently shipping a divergent bundle.
"""
from __future__ import annotations

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
BUNDLE_PATHS = (
    REPO_ROOT / "static" / "js" / "planner-app.js",
    REPO_ROOT / "static" / "js" / "planner-app.jsx",
)

# Markers covering the mobile work (fbb1758), the admission-cohort
# annotation titles (#108), the CompareApp RWD stacking work, the
# candidate-pool chip removal (removeCandidate posts to
# planner:candidate-remove), and the named-group management UI (create /
# rename / delete / move against the group-CRUD endpoints). A marker
# missing from either file means one side of the hand-maintained pair
# has drifted.
SYNC_MARKERS: list[str] = [
    "useIsNarrow",
    "IS_COARSE_POINTER",
    "DayScheduleList",
    "narrowLegible",
    "annotation",
    "COMPARE_STACK_QUERY",
    "isStacked",
    "removeCandidate",
    "/planner/candidates/remove/",
    # Stale-response guard: out-of-order candidate-remove responses must
    # not resurrect a removed chip (request sequence ticket).
    "removeRequestSeq",
    # Named-group management UI (candidate pool bucket -> named group).
    # New handlers + the four group-CRUD endpoint paths must be present
    # in BOTH bundles.
    "_mergePoolGroups",
    "createGroup",
    "renameGroup",
    "splitGroup",
    "moveCourseToGroup",
    "/planner/candidates/group/create/",
    "/planner/candidates/group/rename/",
    "/planner/candidates/group/delete/",
    "/planner/candidates/group/move/",
    # 移除 on the schedule grid is a real 退選 POST (payload.drop_url) with a
    # per-course in-flight / error state, not a client-side filter.
    "drop_url",
    "dropStates",
]


def _combos_source(text: str) -> str:
    """The body of PlannerApp's combination-generating useMemo."""
    start = text.index("const combos = useMemo(")
    end = text.index("}, [poolGroups", start)
    return text[start:end]


@pytest.mark.parametrize(
    "bundle_path",
    BUNDLE_PATHS,
    ids=[path.name for path in BUNDLE_PATHS],
)
def test_remove_from_schedule_posts_a_real_drop(bundle_path: Path) -> None:
    """P8: 移除 must persist. The old handler only filtered client state, so
    the course came back on reload and kept counting toward credits,
    conflict checks and the graduation math."""
    text = bundle_path.read_text(encoding="utf-8")
    assert "codes.filter((x) => x !== c.code)" not in text, (
        f"{bundle_path.name} still removes a course from the schedule with a "
        "pure client-state filter — it must POST payload.drop_url and take "
        "the new schedule from the server response."
    )


@pytest.mark.parametrize(
    "bundle_path",
    BUNDLE_PATHS,
    ids=[path.name for path in BUNDLE_PATHS],
)
def test_combination_source_excludes_enrolled_codes(bundle_path: Path) -> None:
    """P9: an enrolled course must not feed the combination generator, or
    every combination conflicts with the enrolled copy of itself and the
    可行方案組合 section renders nothing."""
    source = _combos_source(bundle_path.read_text(encoding="utf-8"))
    assert "!addedCodes.includes(" in source, (
        f"{bundle_path.name} still builds combination variations from the raw "
        "candidate list; enrolled codes must be filtered out of the source, "
        "not only out of the chip render."
    )


@pytest.mark.parametrize(
    "bundle_path",
    BUNDLE_PATHS,
    ids=[path.name for path in BUNDLE_PATHS],
)
def test_planner_bundle_pair_carries_sync_markers(bundle_path: Path) -> None:
    """Every sync marker must appear in both planner bundle files."""
    text = bundle_path.read_text(encoding="utf-8")
    missing = [marker for marker in SYNC_MARKERS if marker not in text]
    assert not missing, (
        f"{bundle_path.relative_to(REPO_ROOT).as_posix()} is missing the "
        f"marker(s) {missing}. static/js/planner-app.js is the hand-compiled "
        "twin of static/js/planner-app.jsx — there is no build script, so "
        "every behavioral edit must be applied to BOTH files. See the commit "
        "history: 77a5d51 (#108) regenerated the .js from a stale .jsx and "
        "clobbered fbb1758's mobile work. Port the missing feature(s) into "
        "this file (or restore the clobbered version) before merging."
    )
