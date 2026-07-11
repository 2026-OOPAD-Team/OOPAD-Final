"""Stage 2b data migration — legacy bucket labels → named groups.

Before stage 2a, ``CandidatePoolRecord.entries[].bucket`` held an ad-hoc
label (``"g1"``, a graduation deep-link ``"建議N"``, ...). Stage 2a made
the add endpoint put every course in its own group whose id is stored in
``bucket`` and whose display name/order live in ``CandidatePoolRecord.
groups``. This backfills every existing pool onto that shape so the
runtime no longer has to fall back on orphan buckets.

Rules (kept in lockstep with ``apps.planner.views.CandidateAddView``):
  - walk ``entries`` in stored order;
  - the first time a course code appears it opens a new group with a
    fresh short id, a blank name, and the next ``order`` (0, 1, 2, ...),
    and that entry's ``bucket`` is rewritten to the group id;
  - a later entry repeating an already-seen code is dropped — the
    post-refactor model keeps each course in exactly one group, and
    keeping duplicates would break remove-by-code and the idempotent-add
    invariant;
  - a record with no usable entries keeps ``entries == []`` and
    ``groups == []`` untouched.

``generate_group_id`` (``secrets.token_hex(4)``) is intentionally inlined
rather than imported: a historical migration must stay self-contained if
that helper is later renamed or removed, and the id must stay short — a
prior incident wedged an overlong synthetic key into a Postgres column
and broke ``migrate``.
"""
from __future__ import annotations

import secrets

from django.db import migrations

_GROUP_ID_BYTES = 4  # 4 bytes -> 8 hex chars; short by design (see module docstring).


def _new_group_id(used: set[str]) -> str:
    """A short, collision-checked group id for one record's groups."""
    group_id = secrets.token_hex(_GROUP_ID_BYTES)
    while group_id in used:
        group_id = secrets.token_hex(_GROUP_ID_BYTES)
    return group_id


def _iter_codes(entries: object):
    """Yield the non-blank course code of each dict entry, in order."""
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        code = str(entry.get("code") or "").strip()
        if code:
            yield code


def bucket_to_named_group(apps, schema_editor):
    """Rewrite each record's entries onto one id-keyed group per course."""
    CandidatePoolRecord = apps.get_model("planner", "CandidatePoolRecord")
    for record in CandidatePoolRecord.objects.all().iterator():
        new_entries: list[dict] = []
        groups: list[dict] = []
        code_to_group: dict[str, str] = {}
        used_ids: set[str] = set()
        for code in _iter_codes(record.entries):
            if code in code_to_group:
                continue  # same course seen already — merge, drop the dup
            group_id = _new_group_id(used_ids)
            used_ids.add(group_id)
            code_to_group[code] = group_id
            groups.append({"id": group_id, "name": "", "order": len(groups)})
            new_entries.append({"bucket": group_id, "code": code})
        if not new_entries and not groups:
            continue  # empty pool: leave entries/groups as-is
        record.entries = new_entries
        record.groups = groups
        record.save(update_fields=["entries", "groups", "updated_at"])


def named_group_to_bucket(apps, schema_editor):
    """Reverse: collapse groups back to the single legacy ``g1`` bucket.

    Reversible in the way the forward pass is: group ids and names are a
    new concept with no legacy equivalent, so we discard them and reset
    every entry's bucket to ``"g1"`` (the label PlannerView historically
    fell back to), which is exactly the state 0004 shipped with.
    """
    CandidatePoolRecord = apps.get_model("planner", "CandidatePoolRecord")
    for record in CandidatePoolRecord.objects.all().iterator():
        reverted = [{"bucket": "g1", "code": code} for code in _iter_codes(record.entries)]
        if not reverted and not record.groups:
            continue
        record.entries = reverted
        record.groups = []
        record.save(update_fields=["entries", "groups", "updated_at"])


class Migration(migrations.Migration):

    dependencies = [
        ("planner", "0004_candidatepoolrecord_groups"),
    ]

    operations = [
        migrations.RunPython(bucket_to_named_group, named_group_to_bucket),
    ]
