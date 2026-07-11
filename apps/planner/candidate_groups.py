"""UC-3 candidate pool group metadata — id generation and sanitization.

Stage 1 groundwork for turning ``entries[].bucket`` (currently an
ad-hoc string label like ``"g1"``) into a reference to a user-named,
user-ordered group stored in ``CandidatePoolRecord.groups``. Nothing
yet writes group ids into ``entries``; this module only provides the
helpers a later stage will use.
"""
from __future__ import annotations

import secrets

# 4 random bytes -> 8 hex chars. Short by design: a prior incident
# wedged an overlong synthetic key into a Postgres column and broke
# ``migrate``, so group ids must stay short and must never carry a
# course name or other long string.
_GROUP_ID_BYTES = 4

# Pool-size caps (problem A + C). Placed here so both the view layer and
# the test suite import the single source of truth.
#
# MAX_POOL_COURSES: the candidate pool holds at most this many DISTINCT
# course codes. ``TimetablePlanner.generate_combinations`` runs
# ``itertools.product`` over one axis per group, and post-refactor every
# added course is its own group, so the product is ~2^(pool size). 2^12 =
# 4096 combinations enumerate in ~0.03 s, comfortably under the NFR-3 2 s
# SLA; higher pools (18 courses -> 260K versions, ~2.8 s) blow past it.
MAX_POOL_COURSES = 12

# MAX_GROUPS: total candidate groups (including deliberately-empty ones)
# a single pool may hold. Bounds the JSON column and the rendered column
# count; create is refused past it.
MAX_GROUPS = 30

# MAX_GROUP_NAME_LEN: stored group name length ceiling. Enforced in
# ``normalize_groups`` (truncation) so every write path — create, rename,
# and a deep-link label that could be an overlong course name — lands a
# bounded string in storage.
MAX_GROUP_NAME_LEN = 50


def generate_group_id() -> str:
    """Return a short, unique-enough id for a new candidate pool group."""
    return secrets.token_hex(_GROUP_ID_BYTES)


def normalize_groups(raw: object) -> list[dict]:
    """Sanitize a stored ``CandidatePoolRecord.groups`` list.

    Drops malformed rows and rows with a blank/missing ``id``, keeps
    only the first occurrence of a duplicate ``id``, and returns the
    result sorted by ``order`` (ties preserve the original relative
    order). Mirrors the defensive style of
    ``apps.planner.views._normalized_pool_entries`` so junk that lands
    in the JSON column can't propagate further.
    """
    groups: list[dict] = []
    seen_ids: set[str] = set()
    for entry in raw if isinstance(raw, list) else []:
        if not isinstance(entry, dict):
            continue
        group_id = str(entry.get("id") or "").strip()
        if not group_id or group_id in seen_ids:
            continue
        # Truncate to the stored-name ceiling (problem C): every write path
        # normalizes before saving, so a rename or deep-link label that is
        # too long can't wedge an unbounded string into the JSON column.
        name = str(entry.get("name") or "").strip()[:MAX_GROUP_NAME_LEN]
        try:
            order = int(entry.get("order", 0))
        except (TypeError, ValueError):
            order = 0
        seen_ids.add(group_id)
        groups.append({"id": group_id, "name": name, "order": order})
    groups.sort(key=lambda group: group["order"])
    return groups
