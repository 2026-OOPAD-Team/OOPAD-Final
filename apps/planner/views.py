"""Group B+D+F views.

Owner: 黃以謙
"""
from __future__ import annotations

import contextlib
import json
import logging
from collections.abc import Iterable

from django.db import transaction
from django.http import (
    HttpRequest,
    HttpResponse,
    HttpResponseRedirect,
    JsonResponse,
)
from django.urls import reverse
from django.utils.dateparse import parse_datetime
from django.utils.http import urlencode
from django.views import View

# ``resolve_authenticated_student`` is aliased to the old local name so the
# call sites elsewhere in this file stay stable. The helper lives in
# ``apps.core.views`` because graduation / reviews / personalization all
# need the same anti-data-leak rule.
from apps.core import semester as current_semester
from apps.core.json_utils import safe_json_for_script
from apps.core.models import CourseRecord, StudentRecord
from apps.core.services import course_record_to_domain, course_records_to_domain
from apps.core.term_schedule import (
    current_term_index,
    effective_classroom,
    effective_timeslots,
)
from apps.core.views import MobileAwareView
from apps.core.views import (
    resolve_authenticated_student as _resolve_student_record,
)
from apps.planner.candidate_groups import (
    MAX_GROUPS,
    MAX_POOL_COURSES,
    generate_group_id,
    normalize_groups,
)
from apps.planner.services import (
    build_planner_for_student,
    empty_slots_for_student,
    enrollment_simulator,
)
from domain.core.semester_code import SEMESTER_PATTERN
from domain.planner.timetable_planner import MAX_CANDIDATES_PER_SLOT

logger = logging.getLogger(__name__)

# Short-form label for the active term, surfaced on planner pages where
# the long ``CURRENT_SEMESTER_LABEL`` ("114 學年度 · 春季學期") in
# ``apps.courses.views`` would overflow the compact card headers.
# Sourced from the single ``apps.core.semester`` constant so it can't
# drift out of sync at term rollover.
CURRENT_PLANNER_TERM = current_semester.CODE


def _slot_label(day: int, period: int) -> str:
    day_map = {1: "一", 2: "二", 3: "三", 4: "四", 5: "五"}
    return f"週{day_map.get(day, day)} 第 {period} 節"


def _course_brief(course) -> dict:
    """Compact dict representation of a domain course for JSON payloads."""
    return {
        "code": course.code,
        "name": course.name,
        "credits": course.credits,
        "category": course.category_label(),
        "teacher": course.teacher.name,
        "slots": [
            {"day": s.day, "period": s.period, "label": _slot_label(s.day, s.period)}
            for s in course.timeslots
        ],
    }


def _course_react_shape(course) -> dict:
    """Course payload shape consumed by planner-app.jsx.

    The React grid expects ``slots: [{d, p: [...]}]`` with day 0-indexed
    (Mon=0..Fri=4) and periods grouped by day. The backend domain layer
    uses 1-indexed days and flat slot lists, so this adapter does the
    conversion in one place.
    """
    slots_by_day: dict[int, list[int]] = {}
    for s in course.timeslots:
        slots_by_day.setdefault(s.day - 1, []).append(s.period)
    return {
        "id": course.code,           # legacy alias the React grid uses
        "code": course.code,
        "name": course.name,
        "teacher": course.teacher.name if course.teacher else "",
        "credits": course.credits,
        "category": course.category_label(),
        "dept": (
            course.teacher.department if course.teacher else ""
        ),
        "slots": [
            {"d": d, "p": sorted(ps)}
            for d, ps in sorted(slots_by_day.items())
        ],
    }


def _catalog_react_shape() -> list[dict]:
    """All courses in the catalog, React-friendly, for client-side lookups.

    NOTE: callers should prefer ``_catalog_react_shape_for_codes`` whenever
    the set of relevant course codes is bounded, since the full catalog
    (13K+ rows on production) ballooned the planner/compare payloads to
    2-3 MB. Kept available for places that genuinely need the global
    catalog (the EditView active-course resolver still uses it).
    """
    records = list(CourseRecord.objects.select_related("teacher").all())
    index = current_term_index(records)
    return [
        {
            **_course_react_shape(course_record_to_domain(r, index=index)),
            # Hover info for chips/cells; the display name is clean.
            "annotation": r.name_annotation,
        }
        for r in records
    ]


def _catalog_react_shape_for_codes(codes) -> list[dict]:
    """Return React-shape course dicts for only the requested codes.

    Used to trim ``planner_payload.all_courses`` and
    ``compare_payload.all_courses`` from the full catalog (~13K rows,
    2 MB+) down to just the courses the React app needs to render the
    current view — typically the student's enrolled + planned + version-
    referenced + query-string-referenced courses.
    """
    code_set = {c for c in codes if c}
    if not code_set:
        return []
    records = list(
        CourseRecord.objects.select_related("teacher").filter(code__in=code_set),
    )
    index = current_term_index(records)
    return [
        {
            **_course_react_shape(course_record_to_domain(r, index=index)),
            "annotation": r.name_annotation,
        }
        for r in records
    ]


def _student_enrolled_codes(student_record: StudentRecord | None) -> list[str]:
    """Course codes the student has PLANNED or ENROLLED in the active term.

    The ``semester`` clause is load-bearing, not decoration: without it the
    docstring was a lie and a PLANNED row left over from a term that ended
    months ago still rendered on the planner grid and counted toward the
    credit total, while ``DropView`` (always current-term scoped) refused
    to remove it — a 移除 button that could only fail.

    Empty for anonymous demo sessions or unsaved StudentRecord stubs.
    """
    from apps.planner.services import active_course_codes

    return active_course_codes(student_record)


# ---------------------------------------------------------------------------
# UC-3 — multi-version planner
# ---------------------------------------------------------------------------


class PlannerView(MobileAwareView):
    """UC-3: candidate buckets + generate_combinations preview.

    The view emits a single ``planner_payload`` JSON blob that the React
    PlannerApp boots from. Anonymous traffic still gets a usable page —
    the front-end falls back to an empty state when ``available`` is False.

    Query-string bootstrap: ``?slot=<bucket>:<course_code>`` (repeatable)
    pre-populates the candidate pool. The pre-population is server-side
    so a shared URL deep-links into a specific candidate combination.
    """

    template_name = "planner/planner.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        student_record = _resolve_student_record(self.request)

        if student_record is None:
            # Anonymous users don't have any enrolled / saved versions, so
            # the React grid has nothing to look up. Emit an empty
            # ``all_courses`` rather than the full catalog (~13K rows /
            # 2 MB) so the page stays light.
            context["planner_payload"] = safe_json_for_script(
                {
                    "available": False,
                    "reason": "no-student-record",
                    "all_courses": [],
                    "enrolled_codes": [],
                    "candidate_buckets": [],
                    "versions": [],
                },
                ensure_ascii=False,
            )
            context["candidate_buckets"] = []
            context["versions"] = []
            context["version_count"] = 0
            return context

        planner = build_planner_for_student(student_record)

        # Candidate pool = persisted entries FIRST, then ?slot= pairs.
        # The pool used to live ONLY in the query string, so navigating
        # to any plain /planner/ URL silently dropped it — now the
        # CandidatePoolRecord written by the candidate-add/-remove
        # endpoints is the durable source and the query string layers
        # deep-link extras on top.
        from apps.planner.models import CandidatePoolRecord

        pool_record = (
            CandidatePoolRecord.objects.filter(student=student_record).first()
            if student_record.pk
            else None
        )
        persisted_entries = _normalized_pool_entries(
            pool_record.entries if pool_record else [],
        )
        persisted_groups = normalize_groups(
            pool_record.groups if pool_record else [],
        )
        pooled_codes = {entry["code"] for entry in persisted_entries}

        # Parse ``?slot=<label>:<code>`` deep links (graduation / feasibility
        # 套用建議排課). Each NEW code — one not already in the persisted pool
        # — is folded in as a REAL named group so it renders as a manageable
        # isGroup rather than a groupless orphan bucket: a fresh opaque id
        # (never the label, which could be an overlong course name and wedge
        # the JSON key), the deep-link label as the group name, and the next
        # ``order`` appended after the existing groups. Idempotent by code:
        # every GET re-parses ?slot=, so a code already pooled — or repeated
        # within one URL — is skipped, and the same deep link never grows the
        # pool or spawns a duplicate group twice. Junk deep links (no ":" or
        # a blank code) are ignored here and never reach storage.
        deep_link_entries: list[dict] = []
        deep_link_groups: list[dict] = []
        next_order = max(
            (g["order"] for g in persisted_groups), default=-1,
        ) + 1
        seen_deep_codes: set[str] = set()
        # Problem A: the deep-link merge shares the pool's distinct-code cap.
        # ``pooled_codes`` are the codes already persisted; each NEW deep-link
        # code consumes one more slot. Once the pool is full we stop folding
        # in the remaining suggestions and raise a payload flag so the UI can
        # say some were dropped rather than silently discarding them. A pool
        # this large would otherwise make generate_combinations blow past the
        # NFR-3 2 s SLA (product ~2^N over one axis per candidate group).
        candidate_pool_full = False
        raw_slots = self.request.GET.getlist("slot")
        # A deep-linked code the student is already ENROLLED in this term is
        # dropped, never folded in: the pool and this term's enrolled set are
        # disjoint (see ``_enrolled_this_term_codes``). Without this the
        # graduation 套用建議排課 link undid its own purge — land on
        # ``?slot=…``, use 直接選課 (which purges the pool), then any reload
        # or Back navigation to the same URL re-pooled the now-enrolled
        # course as an entry no chip renders and no 移除 button can reclaim,
        # while it still ate one of the MAX_POOL_COURSES slots. Resolved in
        # one query for the whole query string, before the fold below.
        deep_link_enrolled = _enrolled_this_term_codes(
            student_record,
            (raw.split(":", 1)[1].strip() for raw in raw_slots if ":" in raw),
        )
        skipped_enrolled: list[str] = []
        for raw in raw_slots:
            if ":" not in raw:
                continue
            label, code = raw.split(":", 1)
            code = code.strip()
            if not code or code in pooled_codes or code in seen_deep_codes:
                continue
            if code in deep_link_enrolled:
                skipped_enrolled.append(code)
                continue
            if len(pooled_codes) + len(seen_deep_codes) >= MAX_POOL_COURSES:
                candidate_pool_full = True
                break
            seen_deep_codes.add(code)
            group_id = _fresh_group_id(persisted_groups + deep_link_groups)
            deep_link_groups.append(
                {"id": group_id, "name": label.strip(), "order": next_order},
            )
            deep_link_entries.append({"bucket": group_id, "code": code})
            next_order += 1
        if skipped_enrolled:
            logger.info(
                "deep link slots skipped (already enrolled) "
                "student=%s courses=%s",
                getattr(student_record, "student_id", "?"),
                ",".join(skipped_enrolled),
            )

        # Persisted entries FIRST, then deep-link extras.
        merged_entries = [*persisted_entries, *deep_link_entries]

        # Resolve the merged candidate codes against the catalog so we
        # can register them on the planner. Scoped lookup keeps this from
        # materializing the full 13K-row catalog.
        slot_request_codes = [entry["code"] for entry in merged_entries]
        slot_course_lookup = {
            course.code: course
            for course in course_records_to_domain(
                CourseRecord.objects
                .select_related("teacher")
                .filter(code__in=slot_request_codes),
            )
        } if slot_request_codes else {}
        valid_codes: set[str] = set()
        for entry in merged_entries:
            course = slot_course_lookup.get(entry["code"])
            if course is None:
                continue
            valid_codes.add(entry["code"])
            with contextlib.suppress(ValueError):
                planner.add_candidate(entry["bucket"], course)

        # Effective pool = persisted entries/groups (kept verbatim, even when
        # a code currently fails to resolve) plus the deep-link additions
        # whose code resolved. Built once and reused for both persistence and
        # the render-time group list so candidate_groups reflects the exact
        # set that was saved.
        effective_entries = list(persisted_entries)
        effective_groups = list(persisted_groups)
        for entry, group in zip(deep_link_entries, deep_link_groups, strict=True):
            if entry["code"] in valid_codes:
                effective_entries.append(entry)
                effective_groups.append(group)
        effective_groups = normalize_groups(effective_groups)

        # Persist the merged pool back. INTENTIONAL GET side effect:
        # visiting a shared ?slot= deep link folds those courses into the
        # viewer's own saved pool as named groups, so the combination keeps
        # surviving navigation afterwards. Already-persisted entries are kept
        # even when their code currently fails to resolve in the catalog — a
        # temporarily-shrunk catalog (e.g. mid re-import) must not erase the
        # pool. Such entries are only skipped at render time above and
        # reappear once the course exists again. NEW deep-link entries + their
        # groups are persisted only when the code resolves, so junk deep links
        # still never enter storage. A plain GET whose merge equals the stored
        # value (the overwhelmingly common case) skips the write entirely.
        if student_record.pk:
            new_entries = [
                {"bucket": e["bucket"], "code": e["code"]}
                for e in effective_entries
            ]
            new_groups = effective_groups
            stored_entries = list(pool_record.entries or []) if pool_record else []
            stored_groups = list(pool_record.groups or []) if pool_record else []
            should_write = (
                (new_entries != stored_entries or new_groups != stored_groups)
                if pool_record is not None
                else bool(new_entries or new_groups)
            )
            if should_write:
                with transaction.atomic():
                    record, _created = (
                        CandidatePoolRecord.objects
                        .select_for_update()
                        .get_or_create(
                            student=student_record,
                            defaults={
                                "entries": new_entries,
                                "groups": new_groups,
                            },
                        )
                    )
                    if (
                        record.entries != new_entries
                        or record.groups != new_groups
                    ):
                        record.entries = new_entries
                        record.groups = new_groups
                        record.save(
                            update_fields=["entries", "groups", "updated_at"],
                        )

        # The candidate pool only holds what the user explicitly added
        # (批次加入 / 可行性頁 deep links via ?slot=). No auto-filled
        # suggestions here — course recommendation is UC-10's 空堂推薦
        # page, and the previous default seeding surfaced whatever
        # sorted first by course code (華語 sections on the real
        # catalog), which read as a broken recommender.
        # Order and label the buckets by the record's group metadata:
        # ``planner._candidates`` is keyed by opaque group id (persisted
        # entries) or a raw deep-link bucket string (?slot= extras), so we
        # map each key back through ``groups`` for its name/order and let
        # ``_grouped_candidate_buckets`` append any orphan bucket after the
        # named groups — a course never vanishes and a missing group never
        # raises. ``pool_record.groups`` is the source of truth here; the
        # optional deep-link write above only touches ``entries``.
        codes_by_bucket = {
            slot: [c.code for c in courses]
            for slot, courses in planner._candidates.items()
        }
        # ``candidate_groups`` is the full ordered group list (id / name /
        # order) INCLUDING empty groups, which ``candidate_buckets`` omits
        # (a codeless group contributes no bucket). The React planner needs
        # the empty ones to render an empty column and offer it as a move
        # target on first load; the group-CRUD endpoints return the same
        # shape so a session stays in sync without a reload. Sourced from the
        # already-computed ``effective_groups`` (persisted groups plus the
        # resolved deep-link groups just written), so a freshly deep-linked
        # 建議 renders as a named, manageable group on this very request
        # rather than only after a reload.
        candidate_groups = effective_groups
        candidate_buckets = _grouped_candidate_buckets(
            codes_by_bucket, candidate_groups,
        )

        versions = planner.generate_combinations()
        version_dicts = [
            {
                "version_id": v.version_id,
                "course_codes": list(v.course_codes),
            }
            for v in versions
        ]

        enrolled_codes = _student_enrolled_codes(student_record)

        # Build the set of codes the React lookup actually needs:
        # enrolled + planned + every code in any generated version,
        # in any candidate bucket, in any saved persisted version, and
        # whatever the slot=… query string asked for. This trims the
        # ``all_courses`` payload from the full 13K-row catalog down to
        # at most a few dozen rows — the planner page dropped from
        # ~2.5 MB to well under 500 KB after this change.
        relevant_codes: set[str] = set(enrolled_codes)
        for bucket in candidate_buckets:
            relevant_codes.update(bucket.get("candidates") or [])
        for vd in version_dicts:
            relevant_codes.update(vd.get("course_codes") or [])
        relevant_codes.update(slot_request_codes)
        # Persisted versions (UC-5 edit history may reference codes not in
        # the current enrollment any more — e.g. a saved draft).
        from apps.planner.models import TimetableVersionRecord
        for v in TimetableVersionRecord.objects.filter(student=student_record):
            relevant_codes.update(v.course_codes or [])

        all_courses = _catalog_react_shape_for_codes(relevant_codes)

        context["student"] = planner.student
        context["candidate_buckets"] = candidate_buckets
        context["versions"] = version_dicts
        context["version_count"] = len(versions)
        context["planner_payload"] = safe_json_for_script(
            {
                "available": True,
                "student": {
                    "student_id": planner.student.student_id,
                    "name": planner.student.name,
                },
                "all_courses": all_courses,
                "enrolled_codes": enrolled_codes,
                "candidate_buckets": candidate_buckets,
                # Full group list incl. empty groups — see the comment where
                # ``candidate_groups`` is built. Lets the React pool render an
                # empty group column, rename it, and target it with a move.
                "candidate_groups": candidate_groups,
                # Problem A: True when ?slot= suggestions were dropped because
                # the pool hit MAX_POOL_COURSES. The React pool surfaces a
                # visible notice so the merge isn't silently truncated.
                "candidate_pool_full": candidate_pool_full,
                "versions": version_dicts,
                # UC-3 step 4 — the React combo cards POST here to persist
                # a combination as a TimetableVersionRecord.
                "save_version_url": reverse("planner:version-save"),
                "my_schedules_url": reverse("planner:my-schedules"),
                # 直接選課 — candidate chips POST here to enroll a course
                # onto this term's schedule without the compare flow.
                "enroll_url": reverse("planner:enroll"),
                # 移除 on the schedule grid POSTs here: the removal is a real
                # 退選 (the row flips to DROPPED), not client-side state that
                # a reload would undo.
                "drop_url": reverse("planner:drop"),
            },
            ensure_ascii=False,
        )
        return context


# ---------------------------------------------------------------------------
# UC-4 — side-by-side compare
# ---------------------------------------------------------------------------


def _plan_summary(
    *,
    base_codes: list[str],
    plan_codes: list[str],
    course_lookup: dict[str, dict],
) -> dict:
    """Compute the cards' summary stats (credits / empty / diff vs base).

    ``course_lookup`` is the React-shape catalog, so we read credits +
    slots directly. Computed deltas keep the React render thin.
    """
    plan_set = set(plan_codes)
    base_set = set(base_codes)
    added = sorted(plan_set - base_set)
    removed = sorted(base_set - plan_set)

    total_credits = sum(
        course_lookup.get(code, {}).get("credits", 0) for code in plan_codes
    )

    occupied: set[tuple[int, int]] = set()
    conflicts: list[tuple[str, str]] = []
    seen_courses: list[dict] = []
    for code in plan_codes:
        course = course_lookup.get(code)
        if course is None:
            continue
        course_slots: set[tuple[int, int]] = set()
        for s in course["slots"]:
            for p in s["p"]:
                course_slots.add((s["d"], p))
        # Conflict = any slot already in the union from earlier courses.
        clash = course_slots & occupied
        if clash:
            for prev in seen_courses:
                prev_slots = {
                    (s["d"], p) for s in prev["slots"] for p in s["p"]
                }
                if prev_slots & course_slots:
                    conflicts.append((prev["code"], code))
                    break
        occupied |= course_slots
        seen_courses.append(course)

    empty_slot_count = (5 * 15) - len(occupied)

    return {
        "credits": total_credits,
        "empty": empty_slot_count,
        "conflicts": len(conflicts),
        "conflict_pairs": conflicts,
        "added": added,
        "removed": removed,
    }


class CompareView(MobileAwareView):  # UC-4
    """UC-4: side-by-side comparison of saved TimetableVersions.

    Loads the student's persisted versions (via ``load_planner_versions``)
    and computes a real summary per plan. A student with no saved
    versions gets ``plans: []`` while ``available`` stays true — the
    React side renders an honest empty state instead of the synthesized
    demo plans this view used to fabricate.
    """

    template_name = "planner/compare.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        from apps.planner.services import load_planner_versions

        student_record = _resolve_student_record(self.request)

        if student_record is None:
            # No student record → no plans to compare → no catalog needed.
            # Emit an empty ``all_courses`` rather than the full catalog
            # (which was the source of CompareView's 2.5 MB payload).
            context["compare_payload"] = safe_json_for_script(
                {
                    "available": False,
                    "all_courses": [],
                    "base_codes": [],
                    "plans": [],
                },
                ensure_ascii=False,
            )
            return context

        base_codes = _student_enrolled_codes(student_record)
        saved_versions = load_planner_versions(student_record)

        # Build the "plans" list from the student's saved versions. Each
        # plan has a name, course list, and a summary. With no saved
        # versions the list stays empty — the React side renders an
        # honest empty-state card instead of synthesized demo plans.
        plans: list[dict] = []
        for idx, version in enumerate(saved_versions[:3]):
            plans.append({
                "id": version.version_id,
                "name": f"方案 {idx + 1} · {version.version_id}",
                "course_codes": list(version.course_codes),
                "is_base": idx == 0,
            })

        # Build a trimmed catalog that covers only the codes referenced
        # by any plan (base + every variant). Pre-fix CompareView emitted
        # the full 13K-row catalog into ``all_courses`` which pushed the
        # page over 2.5 MB; after the trim it lands under 100 KB even
        # when several plans are present.
        relevant_codes: set[str] = set(base_codes)
        for plan in plans:
            relevant_codes.update(plan.get("course_codes") or [])
        all_courses = _catalog_react_shape_for_codes(relevant_codes)
        course_lookup = {c["code"]: c for c in all_courses}

        # The first saved version (always flagged is_base) is the diff
        # reference; with no plans the current enrollment stands in so
        # the payload's ``base_codes`` stays meaningful.
        base_plan = plans[0] if plans else None
        ref_codes = list(base_plan["course_codes"]) if base_plan else base_codes
        for plan in plans:
            plan["summary"] = _plan_summary(
                base_codes=ref_codes,
                plan_codes=plan["course_codes"],
                course_lookup=course_lookup,
            )

        # Spec dimensions (d) + step 3 for UC-4: per-identity graduation
        # deficit impact and a 延畢 risk marker. A missing graduation
        # config must degrade to grad_available=False, never 500 the page.
        # Skipped entirely when there are no plans to annotate.
        if plans:
            try:
                from apps.graduation.services import (
                    default_target_semester,
                    semesters_until,
                )
                from apps.planner.services import graduation_impact_for_codes

                base_report = graduation_impact_for_codes(student_record, ref_codes)
                semesters_left = semesters_until(
                    default_target_semester(student_record.grade),
                )
                for plan in plans:
                    report = graduation_impact_for_codes(
                        student_record, plan["course_codes"],
                    )
                    deficits = report["per_identity"]
                    base_deficits = base_report["per_identity"]
                    plan["summary"]["grad_available"] = report["available"]
                    plan["summary"]["deficits"] = deficits
                    plan["summary"]["deficit_delta"] = {
                        name: deficit - base_deficits.get(name, 0)
                        for name, deficit in deficits.items()
                    }
                    # Honest heuristic for the spec's 延畢標示: can the total
                    # remaining deficit still fit before the default target
                    # semester at the planner's 25-credit/term ceiling?
                    total_deficit = sum(deficits.values())
                    plan["summary"]["delay_risk"] = (
                        report["available"] and total_deficit > semesters_left * 25
                    )
            except Exception:
                logger.exception("UC-4 graduation impact computation failed")
                for plan in plans:
                    plan["summary"]["grad_available"] = False
                    plan["summary"]["deficits"] = {}
                    plan["summary"]["deficit_delta"] = {}
                    plan["summary"]["delay_risk"] = False

        context["plans"] = plans
        context["compare_payload"] = safe_json_for_script(
            {
                "available": True,
                "all_courses": all_courses,
                "base_codes": ref_codes,
                "plans": plans,
            },
            ensure_ascii=False,
        )
        return context


# ---------------------------------------------------------------------------
# UC-5 — Undo / Redo edit history
# ---------------------------------------------------------------------------


class EditView(MobileAwareView):
    """UC-5: edit history + Undo / Redo controls for a saved version.

    The planner's memento stack is in-memory, so on a fresh request we
    replay the student's persisted ``TimetableVersionRecord`` rows
    through ``save_version`` to rebuild the same stack. That gives us
    a real per-student history derived from saved data — not a
    Potemkin sample list synthesized from the current enrolled
    courses, which was the previous behaviour.
    """

    template_name = "planner/edit.html"

    def get_context_data(self, **kwargs):
        from apps.planner.services import load_planner_versions

        context = super().get_context_data(**kwargs)
        version_id = kwargs.get("version_id", "")
        student_record = _resolve_student_record(self.request)
        if student_record is None:
            context["edit_payload"] = safe_json_for_script({"available": False})
            context["history"] = []
            return context

        planner = build_planner_for_student(student_record)

        # Replay the student's persisted version history through the
        # planner so the memento undo stack mirrors actual saved data.
        # When the student has zero saved versions we fall back to a
        # one-step "current draft" snapshot built from their currently
        # enrolled courses, so the timeline is never empty for a logged-
        # in user. This still beats the old fake "v1-draft / v2-current"
        # invented in the view body.
        from domain.planner.timetable_version import TimetableVersion

        persisted_versions = load_planner_versions(student_record)
        if persisted_versions:
            # ``load_planner_versions`` is newest-first (the record's
            # Meta.ordering), so replay REVERSED — oldest to newest —
            # otherwise the rebuilt memento stack runs backwards in time
            # and the sidebar timeline reads bottom-up.
            ordered_versions = list(reversed(persisted_versions))
            selected_idx = next(
                (
                    idx
                    for idx, v in enumerate(ordered_versions)
                    if v.version_id == version_id
                ),
                None,
            )
            if selected_idx is None:
                # Stale bookmark / renamed version: fall back to the newest
                # saved version rather than silently rendering the oldest
                # draft, and say so in the log so the mismatch is traceable.
                if version_id:
                    logger.info(
                        "EditView: version_id %r not saved for student %s — "
                        "falling back to the newest saved version",
                        version_id,
                        student_record.student_id,
                    )
                selected_idx = len(ordered_versions) - 1
            # Replay only up to the requested version so it ends up as the
            # planner's active version (page title, 目前 marker) instead of
            # whatever happened to be saved last.
            for v in ordered_versions[: selected_idx + 1]:
                planner.save_version(v)
            selected_version = ordered_versions[selected_idx]
            version_id = selected_version.version_id
            version_courses = list(selected_version.course_codes)
        else:
            enrolled = planner.student.enrolled_courses
            version_courses = [c.code for c in enrolled]
            planner.save_version(
                TimetableVersion(
                    version_id=version_id or "current",
                    course_codes=tuple(version_courses),
                )
            )

        # Build the history list with concrete add/remove deltas between
        # consecutive saved states so the sidebar timeline can render
        # green/red dots without inventing them in the template.
        # ``save_version`` pushes the PRE-save snapshot, so the raw undo
        # stack lags one step behind: its bottom entry is the empty
        # planner and the newest saved state is missing entirely. Drop
        # that bottom entry and append the post-replay state so every row
        # is a saved version, oldest first, ending on the requested one.
        timeline = [*planner._undo_stack[1:], planner._capture_memento()]
        history: list[dict] = []
        prev_codes: set[str] = set()
        for idx, memento in enumerate(timeline):
            current_version = next(
                (v for v in memento.versions if v.version_id == memento.active_version_id),
                None,
            )
            current_codes = set(current_version.course_codes) if current_version else set()
            added = sorted(current_codes - prev_codes)
            removed = sorted(prev_codes - current_codes)
            if not added and not removed:
                action = "init"
                summary = "建立草稿"
            elif added and not removed:
                action = "add"
                summary = "加入 " + "、".join(added)
            elif removed and not added:
                action = "remove"
                summary = "移除 " + "、".join(removed)
            else:
                action = "edit"
                summary = (
                    "加入 " + "、".join(added) + "；移除 " + "、".join(removed)
                )
            history.append({
                "step": idx + 1,
                "active_version_id": memento.active_version_id,
                "action": action,
                "summary": summary,
                "added": added,
                "removed": removed,
                # Full snapshot so the client-side stepper can re-render
                # the schedule grid for any history step, not just the
                # latest one.
                "course_codes": sorted(current_codes),
                "is_current": idx == len(timeline) - 1,
            })
            prev_codes = current_codes

        # Courses currently displayed on the schedule grid = the active
        # version's course list, resolved against the catalog in React shape.
        catalog = _catalog_react_shape()
        catalog_lookup = {c["code"]: c for c in catalog}
        active_codes = list(version_courses)
        active_courses = [
            catalog_lookup[code]
            for code in active_codes
            if code in catalog_lookup
        ]
        total_credits = sum(c["credits"] for c in active_courses)

        # Catalog slice covering every code referenced by ANY history
        # step, so the Undo/Redo stepper can rebuild past grids without
        # shipping the full catalog to the page.
        all_history_codes: set[str] = set(active_codes)
        for entry in history:
            all_history_codes.update(entry["course_codes"])
        courses_by_code = {
            code: catalog_lookup[code]
            for code in sorted(all_history_codes)
            if code in catalog_lookup
        }

        # A 1-step history has nothing meaningful to undo to (the bottom
        # memento is the pre-save snapshot), so gate on > 1 instead of
        # the stack merely being non-empty.
        can_undo = len(history) > 1

        context["version_id"] = version_id
        context["history"] = history
        context["can_undo"] = can_undo
        context["can_redo"] = False
        context["active_version_id"] = planner._active_version_id
        context["total_credits"] = total_credits
        context["course_count"] = len(active_courses)
        context["edit_payload"] = safe_json_for_script(
            {
                "available": True,
                "version_id": planner._active_version_id,
                "history": history,
                "active_version_id": planner._active_version_id,
                "active_courses": active_courses,
                "courses_by_code": courses_by_code,
                "total_credits": total_credits,
                "can_undo": can_undo,
                "can_redo": False,
            },
            ensure_ascii=False,
        )
        return context


def _credit_summary_for_student(student_record: StudentRecord) -> dict:
    """Build a real credit-completion summary for the UC-9 header.

    Returns a dict with:
      - ``total_earned`` / ``total_required`` — top-line "100 / 128" numbers
      - ``categories`` — list of ``{name, earned, required}`` derived from
        the rules of the student's primary MAJOR identity (so the labels
        and bars match whatever the requirement table actually defines).

    Falls back to an empty summary if the student has no Major identity
    yet (e.g. anonymous demo session before onboarding).
    """
    from apps.graduation.models import (
        GraduationRequirementRecord,
        StudentCreditBucketRecord,
        StudentIdentityRecord,
    )
    from apps.graduation.services import student_credit_totals

    buckets = (
        {
            row.code_prefix: row.earned_credits
            for row in StudentCreditBucketRecord.objects.filter(student=student_record)
        }
        if student_record.pk
        else {}
    )
    # F31 canonical totals — the same 已修/應修 pair the home, dashboard and
    # feasibility pages show. The per-category bars below still come from the
    # Major's rule buckets, but the top-line numbers are shared so the student
    # never sees the sidebar disagree with the dashboard.
    total_earned, total_required = student_credit_totals(student_record)

    major_record = None
    if student_record.pk:
        identity = (
            StudentIdentityRecord.objects
            .filter(
                student=student_record,
                requirement__identity_type=(
                    GraduationRequirementRecord.IdentityType.MAJOR
                ),
            )
            .select_related("requirement")
            .first()
        )
        if identity:
            major_record = identity.requirement

    if major_record is None:
        return {
            "total_earned": total_earned,
            "total_required": total_required,
            "categories": [],
        }

    categories = []
    for rule in major_record.rules.all().order_by("id"):
        earned = buckets.get(rule.code_prefix, 0)
        # 同一 prefix 可能出現在多條 rule 上，但這裡先 cap 在 rule 所需學分
        # — UI 只想呈現 "達成 / 應修" 的比例，過量學分不要顯示成 "120/48"。
        capped = min(earned, rule.min_credits)
        categories.append({
            "name": rule.name,
            "earned": capped,
            "required": rule.min_credits,
        })

    return {
        "total_earned": total_earned,
        "total_required": total_required,
        "categories": categories,
    }


SEMESTER_LABELS = [
    "大一上", "大一下", "大二上", "大二下",
    "大三上", "大三下", "大四上", "大四下",
]


def _editable_semester_keys(grade: int) -> list[str]:
    """Return the semester indices the student is allowed to edit.

    Each grade owns two semester columns (idx 0..1 = 大一, 2..3 = 大二,
    etc.), autumn first. The current term and everything before is
    locked, because it represents past/current enrollment data. Anything
    strictly later than the current term is editable.

    Which of the grade's two columns is "current" depends on the term we
    are actually in, so the offset comes from ``apps.core.semester.TERM``
    (1 = autumn -> offset 0; 2 = spring and 3 = summer makeup both fold
    onto offset 1, matching the enrollment placement above). Hardcoding
    the spring offset made the immediately following spring read-only
    for the whole autumn term — the single most relevant semester to
    plan rendered without a drop zone and rejected by the save endpoint.

    A pathological grade (<=0 or >4) collapses to "all editable" or
    "nothing editable" rather than throwing — UC-9 must keep rendering
    for the demo even when the seeded student grade is unusual.
    """
    if grade is None or grade <= 0:
        return [str(i) for i in range(8)]
    term_offset = 1 if current_semester.TERM >= 2 else 0
    current_term_idx = (grade - 1) * 2 + term_offset
    return [str(i) for i in range(current_term_idx + 1, 8)]


def _resolve_saved_plan(student_record: StudentRecord) -> dict[str, list[str]]:
    """Return the student's saved future plan as ``{idx: [codes]}`` or empty."""
    from apps.planner.models import FuturePlanRecord

    if not student_record.pk:
        return {}
    record = (
        FuturePlanRecord.objects.filter(student=student_record).first()
    )
    if record is None:
        return {}
    return _normalized_plan(record.plan)


def _normalized_plan(raw: object) -> dict[str, list[str]]:
    """Coerce a stored ``FuturePlanRecord.plan`` into ``{idx: [codes]}``."""
    if not isinstance(raw, dict):
        return {}
    cleaned: dict[str, list[str]] = {}
    for key, codes in raw.items():
        if not isinstance(codes, list):
            continue
        cleaned[str(key)] = [str(c) for c in codes if c]
    return cleaned


def _saved_plan_version(student_record: StudentRecord) -> str | None:
    """Return the optimistic-concurrency token of the student's plan.

    The token is the stored row's ``updated_at`` in ISO form, or ``None``
    when nothing has been saved yet. Every page load ships it and every
    save has to echo it back, which is how ``FuturePlanSaveView`` tells a
    tab that read the current plan apart from one still holding a
    snapshot taken before somebody else's save (P4 data loss).
    """
    from apps.planner.models import FuturePlanRecord

    if not student_record.pk:
        return None
    updated_at = (
        FuturePlanRecord.objects.filter(student=student_record)
        .values_list("updated_at", flat=True)
        .first()
    )
    return updated_at.isoformat() if updated_at is not None else None


class FuturePlannerView(MobileAwareView):
    """UC-9: cross-semester planning and prerequisite validation."""

    template_name = "planner/future_planner.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        student_record = _resolve_student_record(self.request)
        if student_record is None:
            # Anonymous visitor: render an empty-state instead of leaking
            # a real student's planned semesters. The previous demo
            # fallback picked the first student in the DB, but the nav
            # already says 「登入」 in that branch (per the auth guard
            # in templates/components/_nav.html) and the dissonance was
            # confusing on prod.
            context["available"] = False
            context["credit_summary"] = {
                "total_earned": 0,
                "total_required": 0,
                "categories": [],
            }
            context["planner_payload"] = safe_json_for_script({
                "available": False,
                "semesters": SEMESTER_LABELS,
                "predictions": [],
                "current_plan": {str(i): [] for i in range(8)},
                "editable_keys": [],
                "save_url": reverse("planner:future-save"),
                "search_url": reverse("planner:future-search"),
                "candidate_batch_add_url": reverse(
                    "planner:candidate-batch-add",
                ),
                "credit_summary": context["credit_summary"],
            }, ensure_ascii=False)
            return context
        context["available"] = True

        # 1. 準備 8 個學期的標籤
        semesters = list(SEMESTER_LABELS)

        # 2. 推薦預排課程 — sourced from what the student actually has to
        #    take: required-course gaps of their JOINED identities first,
        #    then their own department's required / elective courses.
        #    The previous pipeline asked the 學程 recommender (suggesting
        #    courses for programs the student never joined) and topped up
        #    with order_by("?") random catalog rows labelled 歷年同屆熱門 —
        #    on the real 4475-course catalog that read as pure noise.
        from django.db.models import Count, Q

        from apps.core.models import CourseOffering, CourseRecord
        from apps.graduation.services import required_course_codes_for_student

        # A. 開課統計 (用於預測學期)
        offering_stats = (
            CourseOffering.objects.values("course_code", "term")
            .annotate(count=Count("id"))
        )
        term_lookup = {}
        for item in offering_stats:
            c = item["course_code"]
            t = str(item["term"])
            if c not in term_lookup or item["count"] > term_lookup[c]["count"]:
                term_lookup[c] = {"term": t, "count": item["count"]}

        # B. 已修 / 已排課程不再推薦
        from apps.core.models import StudentCourseEnrollmentRecord
        if student_record.pk:
            taken_codes = set(
                StudentCourseEnrollmentRecord.objects.filter(
                    student=student_record
                ).exclude(
                    status=StudentCourseEnrollmentRecord.Status.DROPPED
                ).values_list("course__code", flat=True)
            )
        else:
            taken_codes = set()

        # B2. Codes the student already dragged into the saved draft.
        #     Selection must exclude these UP FRONT: the previous order
        #     capped the pool at 8 first and only filtered placed chips
        #     at the end, so once the student placed all 8 the tray
        #     stayed empty forever even though the 課程架構 still held
        #     dozens of candidates (tester report).
        saved_plan = _resolve_saved_plan(student_record)
        saved_codes: set[str] = set()
        for codes in saved_plan.values():
            saved_codes.update(codes)
        already_planned = taken_codes | saved_codes

        # C. 最優先：學生已加入身分別（主修/雙主修/輔系/學程）規則裡
        #    還沒修也還沒排的必修課。
        missing_required_codes = (
            required_course_codes_for_student(student_record)
            - already_planned
        )
        suggested_records: list[CourseRecord] = []
        if missing_required_codes:
            suggested_records = list(
                CourseRecord.objects.select_related("teacher")
                .filter(code__in=missing_required_codes)
                .order_by("code")[:8]
            )

        def _fill_suggestions(queryset, cap: int = 8) -> None:
            existing = {record.code for record in suggested_records}
            for record in queryset:
                if len(suggested_records) >= cap:
                    return
                if record.code in existing:
                    continue
                suggested_records.append(record)
                existing.add(record.code)

        # C2. 課程架構上連結的選修課 — the same source UC-10's 空堂推薦
        #     draws from, so the tray keeps offering curriculum-linked
        #     courses after the required gaps are all placed.
        from apps.graduation.models import (
            RequirementCourseRecord,
            StudentIdentityRecord,
        )
        identity_ids = list(
            StudentIdentityRecord.objects
            .filter(student=student_record)
            .values_list("requirement_id", flat=True)
        )
        elective_link_codes: set[str] = set()
        if identity_ids:
            elective_link_codes = set(
                RequirementCourseRecord.objects
                .filter(
                    rule__requirement_id__in=identity_ids,
                    is_required=False,
                )
                .values_list("course__code", flat=True)
            ) - already_planned
        if elective_link_codes and len(suggested_records) < 8:
            _fill_suggestions(
                CourseRecord.objects.select_related("teacher")
                .filter(code__in=elective_link_codes)
                .order_by("code")
            )

        # D. 補本系課程（教師系所或課號前綴符合）：必修優先、再選修。
        #    不足 8 門就少列幾門 — 不再用全目錄隨機課湊數。
        student_dept = (student_record.department or "").strip()

        if student_dept and len(suggested_records) < 8:
            dept_pool = (
                CourseRecord.objects.select_related("teacher")
                .filter(
                    Q(teacher__department=student_dept)
                    | Q(code__startswith=student_dept),
                )
                .exclude(code__in=already_planned)
                .order_by("code")
            )
            _fill_suggestions(dept_pool.filter(category="required"))
            _fill_suggestions(dept_pool.exclude(category="required"))

        predictions = []
        for r in suggested_records:
            predicted = term_lookup.get(r.code, {}).get("term")
            if not predicted:
                predicted = "1" if r.id % 2 == 0 else "2"

            is_required_gap = r.code in missing_required_codes
            # Reason precedence mirrors the selection order; the string
            # renders as the chip subtitle in future-planner.js so the
            # student can tell why each course was picked.
            if is_required_gap:
                reason = "補畢業必修缺額"
            elif r.code in elective_link_codes:
                reason = "課程架構選修"
            elif r.category == "required":
                reason = "本系必修"
            else:
                reason = "本系選修"

            predictions.append({
                "code": r.code,
                "name": r.display_name,
                "annotation": r.name_annotation,
                "credits": r.credits,
                "category": r.get_category_display(),
                "semester": predicted,
                "prereqs": r.prereq_codes,
                "is_required": is_required_gap,
                "reason": reason,
            })

        # 3. Place real enrollments into their ACTUAL semester columns.
        #    The previous code placed courses by enumeration index
        #    ((grade-1)*2 + idx%2), which mislabeled which semester each
        #    course belonged to and dropped COMPLETED rows entirely — so
        #    the grid never matched the 累計學分 header and the placement
        #    "看起來不合理" (tester feedback). Now each non-dropped
        #    enrollment lands in the column for its real semester, relative
        #    to the student's admission year: COMPLETED / ENROLLED fill the
        #    past + current columns (static), PLANNED rows fill their
        #    planned future column (editable).
        current_plan: dict[str, list[dict]] = {str(i): [] for i in range(8)}
        real_enrollments: list = []
        if student_record.pk:
            real_enrollments = list(
                StudentCourseEnrollmentRecord.objects
                .filter(student=student_record)
                .exclude(status=StudentCourseEnrollmentRecord.Status.DROPPED)
                .select_related("course")
                .order_by("semester")
            )

        def _sem_year_term(code: str) -> tuple[int, int] | None:
            try:
                year_s, term_s = code.split("-", 1)
                return int(year_s), int(term_s)
            except (ValueError, AttributeError):
                return None

        # Admission year = earliest enrolled semester's year; fall back to
        # deriving it from the student's grade against the current term.
        admission_year = current_semester.YEAR - max(0, student_record.grade - 1)
        for e in real_enrollments:
            yt = _sem_year_term(e.semester)
            if yt is not None:
                admission_year = min(admission_year, yt[0])

        for e in real_enrollments:
            yt = _sem_year_term(e.semester)
            if yt is None:
                continue
            year, term = yt
            # term 1 = autumn (offset 0), term 2 = spring and term 3 =
            # summer both fold onto offset 1 of that academic year.
            col = (year - admission_year) * 2 + (1 if term >= 2 else 0)
            col = min(max(0, col), 7)
            bucket = current_plan.setdefault(str(col), [])
            if any(c["code"] == e.course.code for c in bucket):
                continue
            bucket.append({
                "code": e.course.code,
                "name": e.course.display_name,
                "credits": e.course.credits,
                "prereqs": e.course.prereq_codes,
            })

        # 4. Merge any FuturePlanRecord rows the student saved earlier.
        #    Only future semester keys get the merge — past/current
        #    columns must always reflect real enrollment data so we
        #    don't paper over the truth with a stale draft.
        editable_keys = _editable_semester_keys(student_record.grade)
        # ``saved_plan`` was resolved up front (B2) so the suggestion
        # pool could exclude already-placed codes before capping.
        if saved_plan:
            saved_codes: set[str] = set()
            for codes in saved_plan.values():
                saved_codes.update(codes)
            saved_lookup = {
                r.code: r for r in CourseRecord.objects.filter(
                    code__in=saved_codes,
                )
            }
            for sem_idx, codes in saved_plan.items():
                if sem_idx not in editable_keys:
                    continue
                placed = current_plan.setdefault(sem_idx, [])
                already = {c["code"] for c in placed}
                for code in codes:
                    if code in already:
                        continue
                    record = saved_lookup.get(code)
                    if record is None:
                        continue
                    placed.append({
                        "code": record.code,
                        "name": record.display_name,
                        "credits": record.credits,
                        "prereqs": record.prereq_codes,
                    })

        # 5. Drop any recommendation chip that's already placed somewhere
        #    in the plan — otherwise the tray and a semester column would
        #    each render a draggable copy of the same chip and the JS
        #    drag-handler would not know which one is canonical.
        placed_codes: set[str] = set()
        for codes in current_plan.values():
            for entry in codes:
                placed_codes.add(entry["code"])
        predictions = [p for p in predictions if p["code"] not in placed_codes]

        # Real credit-completion summary for the page header (was hardcoded
        # "100/128 學分" etc. before — now derived from the student's Major
        # rules + StudentCreditBucketRecord).
        context["credit_summary"] = _credit_summary_for_student(student_record)

        context["planner_payload"] = safe_json_for_script({
            "available": True,
            "semesters": semesters,
            "predictions": predictions,
            "current_plan": current_plan,
            "editable_keys": editable_keys,
            # Baseline the client has to quote on every save so a tab
            # that has been sitting open since before someone else's
            # save cannot overwrite it (see ``_saved_plan_version``).
            "plan_version": _saved_plan_version(student_record),
            "save_url": reverse("planner:future-save"),
            "search_url": reverse("planner:future-search"),
            "candidate_batch_add_url": reverse(
                "planner:candidate-batch-add",
            ),
            "credit_summary": context["credit_summary"],
        }, ensure_ascii=False)
        return context


# UC-9 — Save future plan endpoint
# --------------------------------
# Lives in this module rather than a separate ``api/`` package so the
# planner app stays self-contained. POST-only JSON in / JSON out — the
# template loads ``save_url`` and the CSRF token from the rendered page,
# so we don't need exemption. Anonymous users get 403 by the same rule
# as ``resolve_authenticated_student``.

_MAX_PLAN_KEY = 7
_MIN_PLAN_KEY = 0


def _validate_plan_payload(
    raw: dict,
    *,
    editable_keys: list[str],
    valid_codes: set[str],
) -> tuple[dict[str, list[str]] | None, str | None]:
    """Validate the POST body's ``plan`` field.

    Returns ``(cleaned, None)`` on success or ``(None, error_message)``
    on failure. The cleaned dict's keys are the integer-string indices
    "0".."7" and the values are deduplicated ordered code lists.
    """
    plan = raw.get("plan")
    if not isinstance(plan, dict):
        return None, "plan must be an object"

    cleaned: dict[str, list[str]] = {}
    seen_codes: set[str] = set()
    for raw_key, raw_codes in plan.items():
        key = str(raw_key)
        try:
            key_int = int(key)
        except (TypeError, ValueError):
            return None, f"invalid semester key: {raw_key}"
        if key_int < _MIN_PLAN_KEY or key_int > _MAX_PLAN_KEY:
            return None, f"semester key out of range: {raw_key}"
        if key not in editable_keys:
            return None, f"semester {raw_key} is read-only"
        if not isinstance(raw_codes, list):
            return None, f"semester {raw_key} value must be a list"

        bucket: list[str] = []
        for raw_code in raw_codes:
            code = str(raw_code).strip()
            if not code:
                continue
            if code not in valid_codes:
                return None, f"unknown course code: {code}"
            if code in seen_codes:
                return None, f"duplicate course placement: {code}"
            seen_codes.add(code)
            bucket.append(code)
        if bucket:
            cleaned[key] = bucket
    return cleaned, None


def _plan_version_matches(submitted: object, stored: str | None) -> bool:
    """Is the caller's baseline token still the stored row's token?

    ``submitted`` comes straight off the JSON body, so it can be missing
    or any type at all; anything that is not the stored timestamp counts
    as a stale baseline. ``stored`` is ``None`` when no row exists yet,
    which only a caller that also read "nothing saved" can match.
    Timestamps are compared as datetimes so an equivalent-but-differently
    spelled ISO string (``Z`` vs ``+00:00``) is not mistaken for a
    conflict.
    """
    if stored is None:
        return submitted is None or submitted == ""
    if not isinstance(submitted, str) or not submitted:
        return False
    if submitted == stored:
        return True
    submitted_dt = parse_datetime(submitted)
    stored_dt = parse_datetime(stored)
    return (
        submitted_dt is not None
        and stored_dt is not None
        and submitted_dt == stored_dt
    )


def _plan_detail(plan: dict[str, list[str]]) -> dict[str, list[dict]]:
    """Expand ``{idx: [code]}`` into the chip dicts the front-end renders.

    Deliberately the same shape ``FuturePlannerView`` puts into
    ``current_plan``, so a client that reconciles from a rejected save
    lands on exactly the state a page reload would have given it.
    """
    codes = {code for bucket in plan.values() for code in bucket}
    lookup = {
        record.code: record
        for record in CourseRecord.objects.filter(code__in=codes)
    }
    detail: dict[str, list[dict]] = {}
    for key, bucket in plan.items():
        rows = []
        for code in bucket:
            record = lookup.get(code)
            if record is None:
                # Course pulled from the catalog since the plan was
                # written; the reload path skips it too.
                continue
            rows.append({
                "code": record.code,
                "name": record.display_name,
                "credits": record.credits,
                "prereqs": record.prereq_codes,
            })
        detail[key] = rows
    return detail


class FuturePlanSaveView(View):
    """POST endpoint that upserts the caller's ``FuturePlanRecord``.

    Body (JSON)::

        {"plan": {"4": ["CSIE3220"], "5": ["MATH2010"]}}

    The body also carries ``version``: the ``plan_version`` token the
    page (or the previous save's response) handed the client. It is the
    caller's proof that it is overwriting the plan it actually read.

    Returns ``{"ok": true, "saved_at": "<ISO>", "version": "<ISO>"}`` on
    success, ``{"ok": false, "error": "..."}`` with HTTP 400 on
    validation failure, and HTTP 409 with ``code: "stale_plan"`` plus the
    stored plan when the token is behind the row. Anonymous users get
    HTTP 403 — UC-9 plan persistence is per-student so we refuse to
    materialize an orphan row.

    Django's default CSRF protection applies. The front-end
    (``static/js/future-planner.js``) reads the ``csrftoken`` cookie
    and sends it as the ``X-CSRFToken`` header so legitimate
    same-origin saves succeed while cross-site POSTs from another
    origin against a logged-in session are rejected.
    """

    http_method_names = ["post"]

    def post(self, request, *args, **kwargs):
        student_record = _resolve_student_record(request)
        if student_record is None or not student_record.pk:
            return JsonResponse(
                {"ok": False, "error": "authentication required"},
                status=403,
            )

        try:
            body = json.loads(request.body.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            return JsonResponse(
                {"ok": False, "error": "invalid JSON body"}, status=400,
            )

        editable_keys = _editable_semester_keys(student_record.grade)

        # Pre-collect all codes referenced anywhere in the body so we
        # validate against the catalog with a single query rather than
        # one COUNT per code. The catalog has 13K+ rows so we want a
        # bounded WHERE-IN lookup.
        raw_plan = body.get("plan")
        if not isinstance(raw_plan, dict):
            return JsonResponse(
                {"ok": False, "error": "plan must be an object"},
                status=400,
            )
        referenced_codes: set[str] = set()
        for _key, codes in raw_plan.items():
            if not isinstance(codes, list):
                continue
            for code in codes:
                if isinstance(code, str) and code.strip():
                    referenced_codes.add(code.strip())
        valid_codes = set(
            CourseRecord.objects.filter(code__in=referenced_codes).values_list(
                "code", flat=True,
            )
        )

        cleaned, err = _validate_plan_payload(
            body, editable_keys=editable_keys, valid_codes=valid_codes,
        )
        if err is not None:
            return JsonResponse({"ok": False, "error": err}, status=400)

        from apps.planner.models import FuturePlanRecord

        # Concurrent saves from the same student (e.g. two browser tabs
        # debouncing in parallel) must serialize: we lock the existing
        # row (or insert one) inside a transaction so the JSONField
        # update isn't a last-write-wins race over the same primary
        # key. ``select_for_update`` only blocks within the atomic
        # block; the lock is released as soon as the transaction
        # commits.
        #
        # Merge-by-key, not whole-row overwrite: the front-end only ever
        # serializes the CURRENT ``editable_keys`` window (see
        # ``future-planner.js`` ``planForSave``), so a payload here is
        # always a strict subset of the full plan. Overwriting
        # ``record.plan`` outright used to erase any semester key that had
        # fallen out of the editable window after the student's grade
        # advanced — that semester's draft was still sitting in the DB,
        # but the next autosave silently deleted it (F26 data-loss bug).
        # Keys actually submitted this request — including one explicitly
        # cleared to ``[]`` — still win over whatever was stored before;
        # keys this request never mentioned are left untouched.
        #
        # The lock and the merge together are still not enough, because
        # neither can see that the SUBMITTING tab read a stale plan. A
        # second tab left open since before the last save re-serializes
        # its own snapshot on the next autosave and submits a semester
        # the other tab just filled as ``[]``, which merge-by-key cannot
        # tell apart from a semester the student genuinely emptied — the
        # courses were deleted under a green 已儲存 (P4). So the caller
        # must also quote the ``version`` token it read, and we refuse
        # the write when the row has moved on since.
        submitted_keys = {str(k) for k in raw_plan}
        plan_payload = {key: cleaned.get(key, []) for key in submitted_keys}
        stale_plan: dict[str, list[str]] | None = None
        stored_version: str | None = None
        saved_version = ""
        merged_plan: dict[str, list[str]] = {}
        with transaction.atomic():
            record, created = (
                FuturePlanRecord.objects.select_for_update().get_or_create(
                    student=student_record,
                    defaults={"plan": plan_payload},
                )
            )
            # A row this request just inserted has no prior state, so its
            # baseline is "nothing saved" — the same token a client that
            # rendered before any save is holding.
            normalized_existing = (
                {} if created else _normalized_plan(record.plan)
            )
            stored_version = (
                None if created else record.updated_at.isoformat()
            )
            if _plan_version_matches(body.get("version"), stored_version):
                merged_plan = {**normalized_existing, **plan_payload}
                record.plan = merged_plan
                record.save(update_fields=["plan", "updated_at"])
                # Read the timestamp back instead of trusting the value
                # ``auto_now`` left on the instance: the next save is
                # compared against what the column actually stored, and
                # any precision the backend drops would otherwise turn
                # every later save from this tab into a false conflict.
                record.refresh_from_db(fields=["updated_at"])
                saved_version = record.updated_at.isoformat()
            else:
                # Drop the row ``get_or_create`` may have just inserted:
                # a rejected write must leave no trace. No query may run
                # inside the block after this, so the response body is
                # assembled below.
                transaction.set_rollback(True)
                stale_plan = normalized_existing

        if stale_plan is not None:
            logger.warning(
                "UC-9 refused a stale future plan save for student %s "
                "(client version %r, stored %r)",
                student_record.student_id,
                body.get("version"),
                stored_version,
            )
            return JsonResponse({
                "ok": False,
                "code": "stale_plan",
                "error": "plan was changed elsewhere",
                "version": stored_version,
                "plan": stale_plan,
                # Expanded rows so the client can re-render the columns
                # from the server's copy instead of its own snapshot.
                "plan_detail": _plan_detail(stale_plan),
            }, status=409)

        return JsonResponse({
            "ok": True,
            "saved_at": saved_version,
            "version": saved_version,
            "plan": merged_plan,
        })


class FutureCourseSearchView(View):  # supporting UC-9
    """GET JSON catalog search feeding the future-planner tray.

    The recommendation tray only ever offers up to 8 curriculum-derived
    chips, so the page needs a way to pull arbitrary catalog courses
    into the plan (tester report: no search box to drag courses from).
    Matches on course code, course name, or teacher name; the response
    rows carry the same fields a tray chip needs so the front-end can
    append them to ``state.recommendations`` directly.
    """

    http_method_names = ["get"]

    MAX_RESULTS = 12

    def get(self, request, *args, **kwargs):
        student_record = _resolve_student_record(request)
        if student_record is None:
            return JsonResponse(
                {"results": [], "error": "authentication required"},
                status=403,
            )
        query = (request.GET.get("q") or "").strip()
        if not query:
            return JsonResponse({"results": []})

        from django.db.models import Q

        matches = (
            CourseRecord.objects.select_related("teacher")
            .filter(
                Q(code__icontains=query)
                | Q(name__icontains=query)
                | Q(teacher__name__icontains=query)
            )
            .order_by("code")[: self.MAX_RESULTS]
        )
        results = [
            {
                "code": record.code,
                "name": record.display_name,
                "annotation": record.name_annotation,
                "credits": record.credits,
                "category": record.get_category_display(),
                "prereqs": record.prereq_codes,
                "teacher": record.teacher.name if record.teacher else "",
            }
            for record in matches
        ]
        return JsonResponse({"results": results})


def _write_enrollment_status(
    student_record: StudentRecord,
    course: CourseRecord,
    semester: str,
    status: str,
) -> None:
    """Upsert one (student, course, semester) row at ``status`` and resync.

    The single status-transition write for the 修課紀錄 editor and the
    退選 endpoint: ``update_or_create`` on the unique key so an existing
    row flips instead of spawning a duplicate, ``credits_earned`` only
    carried for a COMPLETED row, and the graduation credit buckets
    resynced afterwards so UC-6 / UC-7 never read a stale total.

    The resync only runs when the transition can actually move credits,
    i.e. COMPLETED on one side of it or the other. Buckets are built from
    COMPLETED rows alone, so resyncing after a 退選 (PLANNED/ENROLLED ->
    DROPPED) recomputed an identical result while deleting and
    recreating every bucket row for that student — a wipe window on a
    hot path in exchange for nothing.
    """
    from apps.core.models import StudentCourseEnrollmentRecord
    from apps.graduation.services import sync_credit_buckets_from_completions

    completed = StudentCourseEnrollmentRecord.Status.COMPLETED
    is_completed = status == completed
    was_completed = StudentCourseEnrollmentRecord.objects.filter(
        student=student_record,
        course=course,
        semester=semester,
        status=completed,
    ).exists()
    StudentCourseEnrollmentRecord.objects.update_or_create(
        student=student_record,
        course=course,
        semester=semester,
        defaults={
            "status": status,
            "credits_earned": course.credits if is_completed else None,
        },
    )
    if is_completed or was_completed:
        sync_credit_buckets_from_completions(student_record)


class RecordsView(MobileAwareView):
    """過往修課紀錄管理 — manual editing of the enrollment history.

    Lists every ``StudentCourseEnrollmentRecord`` for the logged-in
    student and supports adding / deleting rows. Edits resync the
    graduation credit buckets so the UC-6 dashboard and UC-7
    feasibility reflect the change immediately. PDF import of
    transcripts is future work — only manual editing ships now.
    """

    template_name = "planner/records.html"

    # One shared definition, in ``domain.core.semester_code``: a
    # duplicated literal is how the Unicode-digit hole survived a round
    # of hardening on the reviews side only.
    SEMESTER_RE = SEMESTER_PATTERN

    def get_context_data(self, **kwargs):
        from apps.core.models import StudentCourseEnrollmentRecord

        context = super().get_context_data(**kwargs)
        student_record = _resolve_student_record(self.request)
        if student_record is None or not student_record.pk:
            context["available"] = False
            context["rows"] = []
            return context
        context["available"] = True
        context["rows"] = list(
            StudentCourseEnrollmentRecord.objects
            .filter(student=student_record)
            .select_related("course")
            .order_by("-semester", "course__code")
        )
        context["status_choices"] = StudentCourseEnrollmentRecord.Status.choices
        context["saved"] = self.request.GET.get("saved", "")
        context["error"] = self.request.GET.get("error", "")
        context["current_code"] = current_semester.CODE
        return context

    def post(self, request, *args, **kwargs):
        import re

        from apps.core.models import StudentCourseEnrollmentRecord
        from apps.graduation.services import (
            sync_credit_buckets_from_completions,
        )

        student_record = _resolve_student_record(request)
        if student_record is None or not student_record.pk:
            return HttpResponseRedirect(
                f"{reverse('core:login')}?next={reverse('planner:records')}"
            )

        def back(**params):
            return HttpResponseRedirect(
                f"{reverse('planner:records')}?{urlencode(params)}"
            )

        action = request.POST.get("action", "add")

        if action == "delete":
            deleted, _ = (
                StudentCourseEnrollmentRecord.objects
                .filter(
                    pk=request.POST.get("record_id"),
                    student=student_record,  # ownership guard
                )
                .delete()
            )
            if not deleted:
                return back(error="找不到要刪除的紀錄")
            sync_credit_buckets_from_completions(student_record)
            return back(saved="已刪除一筆修課紀錄")

        semester = (request.POST.get("semester") or "").strip()
        course_code = (request.POST.get("course_code") or "").strip().upper()
        status = (request.POST.get("status") or "").strip()

        if not re.match(self.SEMESTER_RE, semester):
            return back(error="學期格式錯誤，請用「113-1」這樣的格式")
        if status not in StudentCourseEnrollmentRecord.Status.values:
            return back(error="無效的狀態")
        course = CourseRecord.objects.filter(code=course_code).first()
        if course is None:
            return back(error=f"找不到課程代碼 {course_code or '(空白)'}")

        # F16 bypass guard: RecordsView is a manual transcript editor, not a
        # fourth enrollment entrance. Minting a current-term ENROLLED row
        # here would skip the offering / prereq / capacity gates that
        # EnrollView enforces, so a student could "select" an unofferable,
        # prereq-short or full course. Current-term ENROLLED is created only
        # through the gated 選課 flow; block it here and log the attempt.
        if (
            semester == current_semester.CODE
            and status == StudentCourseEnrollmentRecord.Status.ENROLLED
        ):
            logger.info(
                "records blocked current-term enrolled bypass "
                "student=%s course=%s",
                getattr(student_record, "student_id", "?"),
                course_code,
            )
            return back(
                error="本學期修課中狀態請至課程搜尋頁使用選課功能，"
                "修課紀錄不可直接新增當期選課",
            )

        _write_enrollment_status(student_record, course, semester, status)
        return back(saved=f"已記錄 {semester} {course.name}")


def _validated_next_url(request: HttpRequest, default: str) -> str:
    """Same-origin ``next`` redirect target for form POST flows.

    Shared by EnrollView and the candidate-pool endpoints so the
    open-redirect guard lives in exactly one place. Falls back to
    ``default`` when ``next`` is absent or fails the same-origin check.
    """
    from django.utils.http import url_has_allowed_host_and_scheme

    candidate = request.POST.get("next", "")
    if candidate and url_has_allowed_host_and_scheme(
        candidate, allowed_hosts={request.get_host()},
    ):
        return candidate
    return default


def _merge_query_params(url: str, params: dict[str, str]) -> str:
    """Merge banner params into ``url``, query-aware.

    The redirect target may already carry a query string (e.g.
    ``/planner/batch-add/?page=3`` from the paginated list), so the
    banner params are merged via urllib.parse instead of blindly
    appending ``?...`` — that used to produce two ``?`` and dump the
    user back on page 1.
    """
    from urllib.parse import parse_qsl, urlsplit, urlunsplit
    from urllib.parse import urlencode as _urlencode

    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    query.update(params)
    return urlunsplit(parts._replace(query=_urlencode(query)))


def _occupied_slot_map(
    active_rows, exclude_code: str | None = None, *, index=None,
) -> dict[tuple, str]:
    """Map ``(day, period) -> course name`` for PLANNED/ENROLLED rows.

    ``exclude_code`` drops every slot contributed by that course so a
    PLANNED row being upgraded to ENROLLED can never be reported as
    clashing with itself. Shared by the 直接選課 (EnrollView) and 套用方案
    (ApplyVersionView) conflict checks so the UC-2 timeslot gate lives in
    exactly one place.

    Slots are this TERM's (``apps.core.term_schedule``): gating a new
    enrolment against the times the student attended last year both
    blocks courses that do not actually clash and waves through ones
    that do. Callers that check several courses in a row should build
    one ``index`` and pass it in rather than paying for one per course.
    """
    rows = [
        e for e in active_rows
        if exclude_code is None or e.course.code != exclude_code
    ]
    if index is None:
        index = current_term_index([e.course for e in rows])
    occupied: dict[tuple, str] = {}
    for e in rows:
        for slot in effective_timeslots(e.course, index=index):
            occupied[(slot.get("day"), slot.get("period"))] = e.course.name
    return occupied


def _first_conflict(
    record: CourseRecord, occupied: dict[tuple, str], *, index=None,
) -> str | None:
    """Return the name of the first course ``record`` clashes with, or None."""
    for slot in effective_timeslots(record, index=index):
        clash = occupied.get((slot.get("day"), slot.get("period")))
        if clash:
            return clash
    return None


def _write_enrolled(student_record: StudentRecord, record: CourseRecord) -> None:
    """Upsert a current-term ENROLLED row for ``record``.

    ``update_or_create`` on the (student, course, semester) unique key so a
    previously DROPPED or PLANNED row for this course this term flips to
    ENROLLED instead of spawning a duplicate. Shared by the 直接選課 and
    套用方案 write paths so the enrolment write stays identical.
    """
    from apps.core.models import StudentCourseEnrollmentRecord

    StudentCourseEnrollmentRecord.objects.update_or_create(
        student=student_record,
        course=record,
        semester=current_semester.CODE,
        defaults={"status": StudentCourseEnrollmentRecord.Status.ENROLLED},
    )


def _gate_and_enroll(
    student_record: StudentRecord, record: CourseRecord,
) -> str | None:
    """Run the F16 gates and the ENROLLED write as one locked step.

    The 容量 gate is a check-then-write: ``_eligibility_gate`` counts this
    term's ENROLLED rows for the course, then ``_write_enrolled`` adds one.
    Neither half held a lock and ``ATOMIC_REQUESTS`` is unset, so with three
    gunicorn workers two students posting 直接選課 for the last seat both
    counted a free seat, both passed and both wrote — the course ended up
    over capacity while the UI kept promising 名額已滿 (P20). Locking the
    ``CourseRecord`` row, which is the row that owns ``capacity``, for the
    whole count-then-write pair serializes the contenders: the loser
    re-counts only after the winner's row is committed and gets exactly the
    message a sequential run would have produced.

    The lock covers one course and is released when this block exits, so
    ``ApplyVersionView`` calls it once per course inside its loop without
    holding anything across unrelated courses. ``select_related`` is
    deliberately not used — the join would extend ``FOR UPDATE`` to the
    teacher row and serialize every other course that teacher offers.

    Returns the user-facing 中文 block reason, or ``None`` once written.
    """
    with transaction.atomic():
        # Re-read under the lock so the gate counts against the row we hold.
        # A course deleted between the caller's lookup and this lock has no
        # row left to lock; fall back to the caller's copy so the gates still
        # run rather than the write slipping through ungated.
        locked = (
            CourseRecord.objects
            .select_for_update()
            .filter(pk=record.pk)
            .first()
        ) or record
        gate_error = EnrollView._eligibility_gate(locked, student_record)
        if gate_error is not None:
            return gate_error
        _write_enrolled(student_record, locked)
    return None


class EnrollView(View):
    """POST /planner/enroll/ — 直接選課.

    Adds a course straight onto this term's 已選課程清單 as an ENROLLED
    ``StudentCourseEnrollmentRecord``; 加入候補 (the candidate pool)
    remains the separate compare-then-pick flow. Accepts a JSON body
    ``{"course_code": "..."}`` from the React planner or a form-encoded
    ``course_code`` (+ optional ``next``) from server-rendered pages.
    Timeslot conflicts with the current schedule are rejected with the
    conflicting course named, mirroring UC-2.
    """

    http_method_names = ["post"]

    def post(self, request, *args, **kwargs):
        from apps.core.models import StudentCourseEnrollmentRecord

        wants_json = "application/json" in (request.content_type or "")
        student_record = _resolve_student_record(request)
        if student_record is None or not student_record.pk:
            if wants_json:
                return JsonResponse(
                    {"ok": False, "error": "authentication required"},
                    status=403,
                )
            return HttpResponseRedirect(
                f"{reverse('core:login')}?next={reverse('planner:batch-add')}"
            )

        if wants_json:
            try:
                body = json.loads(request.body.decode("utf-8") or "{}")
            except (ValueError, UnicodeDecodeError):
                return JsonResponse(
                    {"ok": False, "error": "invalid JSON body"}, status=400,
                )
            course_code = (body.get("course_code") or "").strip()
        else:
            course_code = (request.POST.get("course_code") or "").strip()

        def fail(message: str, status: int):
            if wants_json:
                return JsonResponse(
                    {"ok": False, "error": message}, status=status,
                )
            return HttpResponseRedirect(self._next_url_with_params(
                request, {"enroll_error": message},
            ))

        record = (
            CourseRecord.objects.select_related("teacher")
            .filter(code=course_code)
            .first()
        )
        if record is None:
            return fail(f"未知課程代碼: {course_code or '(空白)'}", 400)

        active_statuses = [
            StudentCourseEnrollmentRecord.Status.PLANNED,
            StudentCourseEnrollmentRecord.Status.ENROLLED,
        ]
        # P18: scoped to the CURRENT term. Unscoped, an active row from any
        # past semester answered "already enrolled" below, so the offering /
        # prereq / capacity gates never ran and no current-term row was ever
        # written; the same rows also made a course finished months ago
        # collide with this term's picks in the conflict gate.
        active = (
            StudentCourseEnrollmentRecord.objects
            .filter(
                student=student_record,
                semester=current_semester.CODE,
                status__in=active_statuses,
            )
            .select_related("course")
        )
        # F07-3 planned→enrolled transition. A matching row that is a
        # CURRENT-TERM PLANNED pick (候選/計畫) is UPGRADED to ENROLLED
        # (已選上) further down — the same lifecycle the model docstring
        # promises but the view never performed. An already-ENROLLED match
        # this term stays an idempotent no-op success, preserving the prior
        # contract. The upgrade still clears the conflict + F16 eligibility
        # gates below, because turning a plan into this term's real
        # enrollment must pass the same checks a fresh 選課 does — otherwise
        # a planned-but-unofferable course would slip past the F16 gates.
        matching = [e for e in active if e.course.code == record.code]
        current_planned = next(
            (
                e for e in matching
                if e.status == StudentCourseEnrollmentRecord.Status.PLANNED
            ),
            None,
        )
        if matching and current_planned is None:
            # Idempotent: re-enrolling something already on the schedule
            # is a no-op success, not an error. The pool purge still runs —
            # a stale candidate entry for an already-enrolled course is the
            # exact state that empties 可行方案組合, so this path reconciles
            # it instead of leaving it to rot.
            pool_entries, pool_groups = _drop_from_candidate_pool(
                student_record, record.code,
            )
            if wants_json:
                return JsonResponse({
                    "ok": True, "course_code": record.code,
                    "already_enrolled": True,
                    "groups": pool_groups,
                    "buckets": _pool_buckets_payload(pool_entries, pool_groups),
                })
            return HttpResponseRedirect(self._next_url_with_params(
                request, {"enrolled": record.code},
            ))

        # UC-2 conflict gate: a course that overlaps the current schedule
        # can't be enrolled directly — the candidate-pool compare flow is
        # the place to resolve that. ``exclude_code`` skips the same course
        # when upgrading a PLANNED row (F07-3), so it can never be reported
        # as clashing with itself.
        term_index = current_term_index(
            [e.course for e in active] + [record],
        )
        occupied = _occupied_slot_map(
            active, exclude_code=record.code, index=term_index,
        )
        clash = _first_conflict(record, occupied, index=term_index)
        if clash:
            return fail(f"與「{clash}」衝堂，無法直接選課", 409)

        # F16 eligibility gates + the write, as one locked step (P20 — see
        # ``_gate_and_enroll``). These run only for a genuinely NEW
        # enrollment — an already-active course short-circuited above as
        # an idempotent no-op, so a repeat 選課 is never blocked here.
        # Each blocked attempt is logged server-side (never silently
        # swallowed). 409 Conflict marks a state that the student must
        # resolve before enrolling.
        #
        # The write is update_or_create, not get_or_create: the (student,
        # course, semester) unique key means a course previously DROPPED this
        # term already has a row. get_or_create would find that DROPPED row
        # and return it unchanged, so the view answered ok:true while the DB
        # stayed dropped — a silent false success. update_or_create flips the
        # existing row (DROPPED here, since PLANNED/ENROLLED short-circuited
        # above as idempotent) to ENROLLED, so the state matches the ok
        # response.
        gate_error = _gate_and_enroll(student_record, record)
        if gate_error is not None:
            logger.info(
                "enroll gate blocked student=%s course=%s: %s",
                getattr(student_record, "student_id", "?"),
                record.code,
                gate_error,
            )
            return fail(gate_error, 409)
        # An enrolled course is not a candidate any more — keep the two sets
        # disjoint server-side and hand the fresh pool back so the client
        # re-renders without a reload.
        pool_entries, pool_groups = _drop_from_candidate_pool(
            student_record, record.code,
        )
        if wants_json:
            return JsonResponse({
                "ok": True,
                "course_code": record.code,
                "semester": current_semester.CODE,
                "groups": pool_groups,
                "buckets": _pool_buckets_payload(pool_entries, pool_groups),
            })
        return HttpResponseRedirect(self._next_url_with_params(
            request, {"enrolled": record.code},
        ))

    @staticmethod
    def _eligibility_gate(record: CourseRecord, student_record: StudentRecord) -> str | None:
        """Return a user-facing 中文 reason to block, or ``None`` to allow.

        Three automatic gates (F16), checked in order:

        1. 當期開課 — a ``CourseOffering`` must exist for this course in the
           current semester (matched on school + code + year + term).
        2. 先修 — every ``prereq_codes`` entry must be a COMPLETED course for
           this student. The completed-set query reuses
           ``load_student_completed_and_planned_course_codes`` so the
           definition of "completed" stays consistent with graduation; the
           membership test mirrors ``feasibility._check_prereqs`` (a prereq
           counts only once done) rather than re-deriving prereq logic in
           the domain layer.
        3. 容量 — when ``capacity`` is positive, the current-term ENROLLED
           headcount for this course must be below it.

        ``add_rule`` (限修條件, free text) is intentionally NOT enforced
        here: NTNU mixes machine-parsable prereq clauses with free-form
        human rules (系所限定、年級限定、需教師同意) in the same field, so an
        automatic block would produce false positives. It stays displayed
        for the student to read and judge.
        """
        from apps.core.models import CourseOffering, StudentCourseEnrollmentRecord
        from apps.graduation.services import (
            load_student_completed_and_planned_course_codes,
        )

        # 1. Current-semester offering gate.
        offered = CourseOffering.objects.filter(
            school=record.school,
            course_code=record.code,
            year=current_semester.YEAR,
            term=current_semester.TERM,
        ).exists()
        if not offered:
            return "本學期未開課，無法選課"

        # 2. Prerequisite gate.
        prereq_codes = record.prereq_codes or []
        if prereq_codes:
            completed_codes, _planned = (
                load_student_completed_and_planned_course_codes(student_record)
            )
            completed = set(completed_codes)
            missing = [code for code in prereq_codes if code not in completed]
            if missing:
                return f"尚未完成先修課：{'、'.join(missing)}"

        # 3. Capacity gate.
        if record.capacity and record.capacity > 0:
            enrolled_count = StudentCourseEnrollmentRecord.objects.filter(
                course=record,
                semester=current_semester.CODE,
                status=StudentCourseEnrollmentRecord.Status.ENROLLED,
            ).count()
            if enrolled_count >= record.capacity:
                return "名額已滿，無法選課"

        return None

    @staticmethod
    def _next_url(request: HttpRequest) -> str:
        """Same-origin redirect target for the form flow (default: batch-add)."""
        return _validated_next_url(request, reverse("planner:batch-add"))

    @classmethod
    def _next_url_with_params(cls, request: HttpRequest, params: dict[str, str]) -> str:
        """Merge banner params into the ``next`` URL, query-aware."""
        return _merge_query_params(cls._next_url(request), params)


class DropView(View):
    """POST /planner/drop/ — 退選 (take a course off this term's schedule).

    The counterpart of ``EnrollView``. The React planner's 移除 control used
    to be pure client state, so the row stayed PLANNED/ENROLLED in the
    database: the course reappeared on the next load and kept counting in
    my-schedules, the credit total, the conflict checks and the graduation
    math. This endpoint performs the real transition through
    ``_write_enrollment_status`` — the same write the 修課紀錄 status editor
    uses, so the graduation buckets resync identically.

    Only a CURRENT-TERM PLANNED / ENROLLED row is droppable; anything else
    (never enrolled, already dropped, a past semester) is refused with a
    user-facing reason and logged, never a silent success. Accepts a JSON
    body ``{"course_code": "..."}`` from the React planner or a
    form-encoded ``course_code`` (+ optional same-origin ``next``).
    """

    http_method_names = ["post"]

    def post(self, request, *args, **kwargs):
        from apps.core.models import StudentCourseEnrollmentRecord

        wants_json = "application/json" in (request.content_type or "")
        student_record = _resolve_student_record(request)
        if student_record is None or not student_record.pk:
            if wants_json:
                return JsonResponse(
                    {"ok": False, "error": "authentication required"},
                    status=403,
                )
            return HttpResponseRedirect(
                f"{reverse('core:login')}?next={reverse('planner:my-schedules')}"
            )

        if wants_json:
            try:
                body = json.loads(request.body.decode("utf-8") or "{}")
            except (ValueError, UnicodeDecodeError):
                return JsonResponse(
                    {"ok": False, "error": "invalid JSON body"}, status=400,
                )
            course_code = (body.get("course_code") or "").strip()
        else:
            course_code = (request.POST.get("course_code") or "").strip()

        def fail(message: str, status: int):
            if wants_json:
                return JsonResponse(
                    {"ok": False, "error": message}, status=status,
                )
            return HttpResponseRedirect(self._next_url_with_params(
                request, {"drop_error": message},
            ))

        # Resolve the course THROUGH the student's own enrollment row.
        # ``CourseRecord`` uniqueness is (school, code), so looking the
        # catalog up by code alone can pick a different school's row and
        # then refuse a drop for a course that really is on this
        # student's schedule. The row already names the right course.
        row = (
            StudentCourseEnrollmentRecord.objects
            .select_related("course")
            .filter(
                student=student_record,
                course__code=course_code,
                semester=current_semester.CODE,
                status__in=(
                    StudentCourseEnrollmentRecord.Status.PLANNED,
                    StudentCourseEnrollmentRecord.Status.ENROLLED,
                ),
            )
            .first()
        )
        if row is None:
            if not CourseRecord.objects.filter(code=course_code).exists():
                return fail(f"未知課程代碼: {course_code or '(空白)'}", 400)
            logger.info(
                "drop skipped student=%s course=%s: not on this term schedule",
                getattr(student_record, "student_id", "?"),
                course_code,
            )
            return fail("這門課不在本學期課表中，無法退選", 409)
        record = row.course

        _write_enrollment_status(
            student_record,
            record,
            current_semester.CODE,
            StudentCourseEnrollmentRecord.Status.DROPPED,
        )
        logger.info(
            "drop student=%s course=%s semester=%s",
            getattr(student_record, "student_id", "?"),
            record.code,
            current_semester.CODE,
        )
        if wants_json:
            # The client rebuilds its schedule from this list rather than
            # optimistically filtering, so a failed / partial drop can never
            # leave the grid disagreeing with the database.
            return JsonResponse({
                "ok": True,
                "course_code": record.code,
                "semester": current_semester.CODE,
                "enrolled_codes": _student_enrolled_codes(student_record),
            })
        return HttpResponseRedirect(self._next_url_with_params(
            request, {"dropped": record.code},
        ))

    @classmethod
    def _next_url_with_params(
        cls, request: HttpRequest, params: dict[str, str],
    ) -> str:
        """Merge banner params into the ``next`` URL (default: my-schedules)."""
        return _merge_query_params(
            _validated_next_url(request, reverse("planner:my-schedules")),
            params,
        )


# ---------------------------------------------------------------------------
# F05 — apply a saved version onto the real schedule
# ---------------------------------------------------------------------------

APPLY_RESULT_SESSION_KEY = "planner_apply_result"


class ApplyVersionView(View):
    """POST /planner/<version_id>/apply/ — 一鍵套用方案為實際課表.

    Turns a saved ``TimetableVersionRecord`` into this term's real 已選課程
    by ENROLLING each of its courses. 套用 = 直接選課: every course must
    clear the SAME gates a manual 選課 does, reusing
    ``EnrollView._eligibility_gate`` (當期開課 / 先修 / 容量) and the shared
    ``_occupied_slot_map`` / ``_first_conflict`` timeslot check — nothing
    is re-derived here.

    Merge semantics (never clears the existing schedule):
      - eligible, conflict-free courses are ENROLLED (a matching PLANNED
        candidate this term is upgraded in place);
      - a course already ENROLLED this term is an idempotent skip;
      - a course that clashes with the existing schedule OR an
        earlier-applied course in the same plan, or that fails a gate, is
        NOT written and is collected into 未套用 with a per-course reason.

    Enrolled courses (applied here or already ENROLLED) are purged from the
    candidate pool through ``_drop_from_candidate_pool``, the same helper
    ``EnrollView`` uses, so 套用 leaves the pool and this term's enrolled
    set disjoint.

    The outcome is stashed one-shot in the session and surfaced as a
    banner on the my-schedules page (never silently swallowed). Anonymous
    users are redirected to login, writing nothing.
    """

    http_method_names = ["post"]

    def post(self, request, version_id, *args, **kwargs):
        from apps.core.models import StudentCourseEnrollmentRecord
        from apps.planner.models import TimetableVersionRecord

        student_record = _resolve_student_record(request)
        if student_record is None or not student_record.pk:
            login_next = reverse("planner:my-schedules")
            return HttpResponseRedirect(
                f"{reverse('core:login')}?next={login_next}"
            )

        my_schedules_url = reverse("planner:my-schedules")
        version = (
            TimetableVersionRecord.objects
            .filter(student=student_record, version_id=version_id)
            .first()
        )
        if version is None:
            self._stash(request, {
                "error": f"找不到方案 {version_id}",
                "applied": [], "already": [], "rejected": [],
            })
            return HttpResponseRedirect(my_schedules_url)

        codes = [c for c in (version.course_codes or []) if c]
        records_by_code = {
            r.code: r
            for r in CourseRecord.objects.select_related("teacher").filter(
                code__in=codes,
            )
        }

        # P18: same current-term scope EnrollView uses, so 套用方案 measures
        # 衝堂 against this term's schedule only — a course finished in a
        # past semester used to veto the slot it once occupied.
        active = list(
            StudentCourseEnrollmentRecord.objects
            .filter(
                student=student_record,
                semester=current_semester.CODE,
                status__in=[
                    StudentCourseEnrollmentRecord.Status.PLANNED,
                    StudentCourseEnrollmentRecord.Status.ENROLLED,
                ],
            )
            .select_related("course")
        )
        enrolled_this_term = {
            e.course.code for e in active
            if e.status == StudentCourseEnrollmentRecord.Status.ENROLLED
        }
        # Slots claimed by courses applied earlier in THIS batch, so the
        # plan's courses are checked against each other as well as the
        # existing schedule.
        applied_slots: dict[tuple, str] = {}

        applied: list[str] = []
        already: list[str] = []
        rejected: list[dict[str, str]] = []

        # One term index for the whole batch: the plan's courses and the
        # existing schedule are all resolved from it, so a 10-course plan
        # does not rebuild the same index 20 times.
        term_index = current_term_index(
            [e.course for e in active] + list(records_by_code.values()),
        )

        for code in codes:
            record = records_by_code.get(code)
            if record is None:
                rejected.append({
                    "code": code, "name": code, "reason": "查無此課程",
                })
                continue
            if code in enrolled_this_term:
                already.append(code)
                continue

            # Conflict gate — existing PLANNED/ENROLLED (minus this same
            # course) plus courses already applied in this batch.
            occupied = _occupied_slot_map(active, exclude_code=code, index=term_index)
            occupied.update(applied_slots)
            clash = _first_conflict(record, occupied, index=term_index)
            if clash:
                rejected.append({
                    "code": code, "name": record.name,
                    "reason": f"與「{clash}」衝堂",
                })
                continue

            # F16 eligibility gates + the write, through the same locked
            # helper 直接選課 uses (P20), so 套用方案 cannot overfill a course
            # either. One lock per course, taken and released inside this
            # iteration: the plan's other courses are never held hostage to
            # a contended one.
            gate_error = _gate_and_enroll(student_record, record)
            if gate_error is not None:
                logger.info(
                    "apply gate blocked student=%s version=%s course=%s: %s",
                    getattr(student_record, "student_id", "?"),
                    version_id, record.code, gate_error,
                )
                rejected.append({
                    "code": code, "name": record.name, "reason": gate_error,
                })
                continue

            applied.append(code)
            enrolled_this_term.add(code)
            for slot in effective_timeslots(record, index=term_index):
                applied_slots[(slot.get("day"), slot.get("period"))] = record.name

        # Same disjointness invariant EnrollView keeps: a course that is now
        # a real enrolment is no longer a candidate. 套用方案 writes through
        # the same ``_write_enrolled``, so it must purge the pool too —
        # otherwise every applied course stays in ``CandidatePoolRecord``
        # while ENROLLED, where the client filters it out of the visible
        # chips (no 移除 button, and the 拆成獨立組 control needs more than
        # one visible candidate so it is not rendered either) while it still
        # consumes one of the ``MAX_POOL_COURSES`` slots. ``already`` is
        # purged for the same reason EnrollView's idempotent path purges: a
        # pooled copy of an already-enrolled course is exactly the stale
        # state to reconcile. ``rejected`` courses were NOT enrolled, so they
        # stay in the pool as live candidates.
        for code in applied + already:
            _drop_from_candidate_pool(student_record, code)

        self._stash(request, {
            "version_id": version_id,
            "applied": applied,
            "already": already,
            "rejected": rejected,
        })
        logger.info(
            "apply version student=%s version=%s applied=%d already=%d rejected=%d",
            getattr(student_record, "student_id", "?"),
            version_id, len(applied), len(already), len(rejected),
        )
        return HttpResponseRedirect(my_schedules_url)

    @staticmethod
    def _stash(request, payload: dict) -> None:
        """One-shot flash: MySchedulesView pops it on the next render."""
        request.session[APPLY_RESULT_SESSION_KEY] = payload


# ---------------------------------------------------------------------------
# UC-3 — persisted candidate pool endpoints
# ---------------------------------------------------------------------------


def _candidate_wants_json(request: HttpRequest) -> bool:
    """JSON contract trigger: fetch posts send ``Accept: application/json``."""
    accept = request.headers.get("Accept") or ""
    return (
        "application/json" in accept
        or "application/json" in (request.content_type or "")
    )


def _candidate_request_fields(request: HttpRequest) -> tuple[str, str]:
    """Extract ``(course_code, bucket)`` from a form- or JSON-encoded POST."""
    if "application/json" in (request.content_type or ""):
        try:
            body = json.loads(request.body.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            body = {}
        course_code = str(body.get("course_code") or "").strip()
        bucket = str(body.get("bucket") or "").strip()
    else:
        course_code = (request.POST.get("course_code") or "").strip()
        bucket = (request.POST.get("bucket") or "").strip()
    return course_code, bucket


def _candidate_body_fields(
    request: HttpRequest, *fields: str,
) -> dict[str, str]:
    """Extract named string fields from a form- or JSON-encoded POST.

    Generalizes ``_candidate_request_fields`` for the group-CRUD endpoints,
    which each read a different small set of fields (``group_id``, ``name``,
    ``code``, ``target_group_id``). Missing fields come back as ``""`` so a
    handler can validate presence itself, and every value is stripped the
    same way the add / remove path strips ``course_code``.
    """
    if "application/json" in (request.content_type or ""):
        try:
            body = json.loads(request.body.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            body = {}
        if not isinstance(body, dict):
            body = {}
        return {f: str(body.get(f) or "").strip() for f in fields}
    return {f: (request.POST.get(f) or "").strip() for f in fields}


def _fresh_group_id(groups: list[dict]) -> str:
    """A generated group id guaranteed not to collide with existing ones."""
    existing = {g["id"] for g in groups}
    group_id = generate_group_id()
    while group_id in existing:
        group_id = generate_group_id()
    return group_id


def _normalized_pool_entries(raw: object) -> list[dict]:
    """Sanitize a stored ``CandidatePoolRecord.entries`` list.

    Drops malformed rows and deduplicates (bucket, code) pairs while
    preserving order, so junk that ever lands in the JSON column can't
    propagate into the planner payload.
    """
    entries: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for entry in raw if isinstance(raw, list) else []:
        if not isinstance(entry, dict):
            continue
        bucket = str(entry.get("bucket") or "").strip()
        code = str(entry.get("code") or "").strip()
        if not bucket or not code or (bucket, code) in seen:
            continue
        seen.add((bucket, code))
        entries.append({"bucket": bucket, "code": code})
    return entries


def _pool_without_code(
    record, course_code: str, bucket: str = "",
) -> tuple[list[dict], list[dict]]:
    """``record``'s pool with ``course_code`` removed, drained groups reclaimed.

    Pure computation over the stored JSON columns — the caller owns the
    lock and the save. ``bucket`` scopes the removal to one group; blank
    removes the code from EVERY bucket.

    Empty-group reclaim is scoped to THIS removal: only the source
    group(s) drained to empty by removing ``course_code`` are reclaimed,
    so a removed course leaves no ghost heading. Groups the user
    deliberately created empty (or emptied earlier) are left untouched —
    otherwise 「新增組」 would be silently wiped by the next unrelated
    removal.
    """
    all_entries = _normalized_pool_entries(record.entries)
    entries = [
        e for e in all_entries
        if not (
            e["code"] == course_code
            and (not bucket or e["bucket"] == bucket)
        )
    ]
    removed_buckets = {
        e["bucket"] for e in all_entries
        if e["code"] == course_code
        and (not bucket or e["bucket"] == bucket)
    }
    live_buckets = {e["bucket"] for e in entries}
    groups = [
        g for g in normalize_groups(record.groups)
        if g["id"] in live_buckets or g["id"] not in removed_buckets
    ]
    return entries, groups


def _drop_from_candidate_pool(
    student_record: StudentRecord, course_code: str,
) -> tuple[list[dict], list[dict]]:
    """Take ``course_code`` out of the student's saved candidate pool.

    A course that just became a real enrollment is no longer a candidate.
    Leaving it behind made every generated combination conflict with the
    enrolled copy of itself — the 可行方案組合 section emptied out and
    stayed empty across reloads — while the invisible entry still counted
    toward the group's 選 1 / N display and consumed one of the
    ``MAX_POOL_COURSES`` slots with no UI to reclaim it.

    Returns the resulting ``(entries, groups)`` so the caller can echo the
    fresh pool back to the client. A student with no pool yet is a no-op:
    the record is never created here.
    """
    from apps.planner.models import CandidatePoolRecord

    with transaction.atomic():
        record = (
            CandidatePoolRecord.objects
            .select_for_update()
            .filter(student=student_record)
            .first()
        )
        if record is None:
            return [], []
        entries, groups = _pool_without_code(record, course_code)
        # Compare against the NORMALIZED stored value, not the raw JSON:
        # ``_pool_without_code`` returns normalized shapes, so comparing
        # them with whatever happens to sit in the column made an
        # untouched pool look changed and rewrote the row (plus its
        # ``updated_at``) on every 選課, including the common case where
        # the enrolled course was never a candidate at all.
        if (
            entries != _normalized_pool_entries(record.entries)
            or groups != normalize_groups(record.groups)
        ):
            record.entries = entries
            record.groups = groups
            record.save(update_fields=["entries", "groups", "updated_at"])
    return entries, groups


def _enrolled_this_term_codes(
    student_record: StudentRecord | None, course_codes: Iterable[str],
) -> set[str]:
    """The subset of ``course_codes`` already on this term's schedule.

    The read side of the same invariant ``_drop_from_candidate_pool``
    maintains on the write side: the candidate pool and this term's
    schedule are disjoint. Enrolling (直接選課 / 套用方案) purges the
    pool; this lookup keeps the other direction shut so a course already
    on the schedule cannot be pooled back in.

    PLANNED counts as well as ENROLLED, because that is the set the
    client hides: the React planner drops every code in
    ``payload.enrolled_codes`` (``_student_enrolled_codes``, PLANNED +
    ENROLLED) from the visible chips. Excluding only ENROLLED here left
    a PLANNED course poolable as an entry that renders no chip, has no
    移除 button and still eats one of the ``MAX_POOL_COURSES`` slots —
    the same ghost state, reached through PLANNED instead. A past-term
    or DROPPED row says nothing about this term, so those remain
    legitimate candidates.

    Batched on purpose: the multi-code entrances (批次加入候選池, the
    ``?slot=`` deep-link merge) check a whole list per request, so one
    ``IN`` query serves them instead of one query per code. An anonymous
    or unsaved student, or an empty list, resolves to the empty set
    without touching the database.
    """
    from apps.core.models import StudentCourseEnrollmentRecord

    codes = {code for code in course_codes if code}
    if student_record is None or not student_record.pk or not codes:
        return set()
    return set(
        StudentCourseEnrollmentRecord.objects
        .filter(
            student=student_record,
            course__code__in=codes,
            semester=current_semester.CODE,
            status__in=(
                StudentCourseEnrollmentRecord.Status.PLANNED,
                StudentCourseEnrollmentRecord.Status.ENROLLED,
            ),
        )
        .values_list("course__code", flat=True)
    )


def _is_enrolled_this_term(
    student_record: StudentRecord, course_code: str,
) -> bool:
    """True when ``course_code`` is on this term's schedule already.

    Single-code shorthand over ``_enrolled_this_term_codes`` so every
    entrance to the pool decides "already on the schedule?" by the exact
    same query.
    """
    return bool(_enrolled_this_term_codes(student_record, [course_code]))


def _bucket_label(name: str, codes: list[str], position: int) -> str:
    """Display label for a candidate group.

    Prefers the user-given ``name``; when blank, falls back to the single
    course code (the default one-course-per-group case) or a 1-based
    positional label, so a group heading is never rendered empty.
    """
    name = (name or "").strip()
    if name:
        return name
    if len(codes) == 1:
        return codes[0]
    return f"候選組 {position}"


def _grouped_candidate_buckets(
    codes_by_bucket: dict[str, list[str]], groups: list[dict],
) -> list[dict]:
    """Assemble the ``candidate_buckets`` payload from a bucket→codes map
    plus the record's group metadata.

    Named groups render first in their stored ``order`` (``groups`` is
    expected already order-sorted by ``normalize_groups``). A bucket that
    carries codes but has no matching group — unmigrated ``g1`` rows or a
    graduation deep-link ``建議N`` bucket — is appended after as a synthetic
    group keyed by its raw bucket string, so a candidate never disappears
    and a missing group never raises. Groups whose courses all failed to
    resolve against the catalog (empty ``codes``) contribute nothing.
    """
    payload: list[dict] = []
    emitted: set[str] = set()
    for group in groups:
        gid = group["id"]
        codes = codes_by_bucket.get(gid)
        if not codes:
            continue
        emitted.add(gid)
        payload.append({
            "id": gid,
            "label": _bucket_label(
                group.get("name", ""), codes, len(payload) + 1,
            ),
            "candidates": codes,
            "picked": None,
        })
    for bucket, codes in codes_by_bucket.items():
        if bucket in emitted or not codes:
            continue
        payload.append({
            "id": bucket,
            "label": _bucket_label("", codes, len(payload) + 1),
            "candidates": codes,
            "picked": None,
        })
    return payload


def _pool_buckets_payload(
    entries: list[dict], groups: list[dict],
) -> list[dict]:
    """Pool entries + group metadata → the ``candidate_buckets`` shape."""
    codes_by_bucket: dict[str, list[str]] = {}
    for entry in entries:
        codes_by_bucket.setdefault(entry["bucket"], []).append(entry["code"])
    return _grouped_candidate_buckets(codes_by_bucket, groups)


class _CandidatePoolEndpointBase(View):
    """Shared plumbing for the candidate add / remove POST endpoints.

    Contract (mirrored by the React planner and the server-rendered
    forms):

    - form POST → 302 to the validated same-origin ``next`` (default
      ``planner:planner``) with a banner param appended query-aware
    - fetch POST with ``Accept: application/json`` → JSON
      ``{"ok": true, "buckets": [...]}`` in the
      ``planner_payload.candidate_buckets`` shape
    - anonymous → login redirect (form) / 403 ``{"ok": false,
      "reason": "anonymous"}`` (json)
    """

    http_method_names = ["post"]

    def post(self, request, *args, **kwargs):
        wants_json = _candidate_wants_json(request)
        student_record = self._require_student(request, wants_json)
        if isinstance(student_record, HttpResponse):
            return student_record

        course_code, bucket = _candidate_request_fields(request)
        if not course_code:
            return self._fail(request, wants_json, "缺少課程代碼", 400)
        return self.handle(
            request,
            wants_json=wants_json,
            student_record=student_record,
            course_code=course_code,
            bucket=bucket,
        )

    @staticmethod
    def _require_student(
        request: HttpRequest, wants_json: bool,
    ) -> StudentRecord | HttpResponse:
        """Shared IDOR / anonymous guard for every candidate-pool endpoint.

        The pool is always bound to ``request.user``'s own student record,
        never a caller-supplied id. Returns the resolved record, or an
        ``HttpResponse`` to short-circuit an anonymous caller: 403 JSON for
        fetch posts, a login redirect (carrying a same-origin ``next``) for
        form posts.
        """
        student_record = _resolve_student_record(request)
        if student_record is not None and student_record.pk:
            return student_record
        if wants_json:
            return JsonResponse(
                {"ok": False, "reason": "anonymous"}, status=403,
            )
        # Send the user back to the page they acted on after logging in,
        # not a hardcoded planner page — the POSTed "next" is
        # same-origin-validated before reuse.
        origin = _validated_next_url(request, reverse("planner:planner"))
        return HttpResponseRedirect(
            f"{reverse('core:login')}?{urlencode({'next': origin})}"
        )

    def handle(self, request: HttpRequest, **kwargs) -> HttpResponse:  # pragma: no cover — abstract
        raise NotImplementedError

    @staticmethod
    def _fail(
        request: HttpRequest, wants_json: bool, message: str, status: int,
    ) -> HttpResponse:
        if wants_json:
            return JsonResponse(
                {"ok": False, "error": message}, status=status,
            )
        return HttpResponseRedirect(_merge_query_params(
            _validated_next_url(request, reverse("planner:planner")),
            {"candidate_error": message},
        ))

    @staticmethod
    def _succeed(
        request: HttpRequest, wants_json: bool, entries: list[dict],
        groups: list[dict], banner: dict[str, str],
    ) -> HttpResponse:
        if wants_json:
            return JsonResponse(
                {"ok": True, "buckets": _pool_buckets_payload(entries, groups)},
            )
        return HttpResponseRedirect(_merge_query_params(
            _validated_next_url(request, reverse("planner:planner")),
            banner,
        ))

    @staticmethod
    def _succeed_group(
        request: HttpRequest, wants_json: bool, entries: list[dict],
        groups: list[dict], banner: dict[str, str],
        extra: dict | None = None,
    ) -> HttpResponse:
        """Success response for the group-CRUD endpoints.

        Unlike ``_succeed`` (add / remove), the JSON body also carries the
        full ``groups`` list — id / name / order for every group including
        empty ones, which ``buckets`` alone omits because a codeless group
        contributes no bucket. The front-end needs those empty groups to
        render an empty column. ``extra`` folds in endpoint-specific keys
        (e.g. the freshly created ``group``).
        """
        if wants_json:
            body = {
                "ok": True,
                "groups": groups,
                "buckets": _pool_buckets_payload(entries, groups),
            }
            if extra:
                body.update(extra)
            return JsonResponse(body)
        return HttpResponseRedirect(_merge_query_params(
            _validated_next_url(request, reverse("planner:planner")),
            banner,
        ))


class CandidateAddView(_CandidatePoolEndpointBase):
    """POST /planner/candidates/add/ — persist a course into the pool.

    Fields: ``course_code`` (required), ``next`` (optional same-origin
    redirect). Unknown course codes bounce back with ``?candidate_error=…``
    (form) or a 400 JSON body — never a 500.

    Each newly added course lands in its own fresh candidate group (the
    graduation deep-link "one bucket per course" default): a group with a
    generated id, a blank name, and the next ``order``. ``entries[].bucket``
    stores that group id. Re-adding a course already anywhere in the pool
    is idempotent — no second entry, no second group — so the posted
    ``bucket`` field is intentionally ignored (users merge groups later via
    the group-CRUD flow, not by re-adding).

    A course already ENROLLED this term is refused (409 / banner): the pool
    and this term's enrolled set are disjoint, the other half of the
    invariant that 直接選課 and 套用方案 keep by purging.
    """

    def handle(self, request, *, wants_json, student_record, course_code,
               bucket):
        from apps.planner.models import CandidatePoolRecord

        if not CourseRecord.objects.filter(code=course_code).exists():
            return self._fail(
                request, wants_json, f"未知課程代碼: {course_code}", 400,
            )

        # The pool and this term's schedule are disjoint. Accepting a
        # course already on the schedule minted an entry the client
        # filters out of the visible chips (no chip means no 移除 button)
        # that still consumed one of the MAX_POOL_COURSES slots, with no UI
        # left to reclaim it. Refuse loudly (409 +
        # a banner reason, never a silent no-op) and BEFORE the pool row is
        # locked, so the refusal writes nothing at all: no entry, no group,
        # and no empty CandidatePoolRecord for a student who had none.
        if _is_enrolled_this_term(student_record, course_code):
            logger.info(
                "candidate add blocked (already on schedule) student=%s "
                "course=%s",
                getattr(student_record, "student_id", "?"),
                course_code,
            )
            return self._fail(
                request, wants_json,
                f"{course_code} 已在本學期課表中，不需加入候選池", 409,
            )

        # Serialize concurrent pool edits (two tabs adding at once) the
        # same way FuturePlanSaveView does: lock the row inside the
        # transaction so the JSON list update isn't last-write-wins.
        pool_full = False
        with transaction.atomic():
            record, _created = (
                CandidatePoolRecord.objects.select_for_update().get_or_create(
                    student=student_record, defaults={"entries": []},
                )
            )
            entries = _normalized_pool_entries(record.entries)
            groups = normalize_groups(record.groups)
            distinct_codes = {e["code"] for e in entries}
            if course_code not in distinct_codes:
                # Problem A: a NEW distinct code is refused once the pool is
                # already at MAX_POOL_COURSES, keeping generate_combinations
                # under the NFR-3 2 s SLA. Re-adding a code already in the
                # pool stays idempotent (below) and is never blocked.
                if len(distinct_codes) >= MAX_POOL_COURSES:
                    pool_full = True
                else:
                    # A newly added course always lands in a brand-new
                    # single-course group, so it structurally cannot exceed
                    # the F25 per-group cap (MAX_CANDIDATES_PER_SLOT); that
                    # cap is enforced on the write endpoints that can GROW a
                    # group (CandidateGroupMoveView).
                    group_id = _fresh_group_id(groups)
                    next_order = (
                        max((g["order"] for g in groups), default=-1) + 1
                    )
                    groups.append(
                        {"id": group_id, "name": "", "order": next_order},
                    )
                    entries.append({"bucket": group_id, "code": course_code})
            if not pool_full:
                record.entries = entries
                record.groups = groups
                record.save(
                    update_fields=["entries", "groups", "updated_at"],
                )
        if pool_full:
            return self._fail(
                request, wants_json,
                f"候選池已達 {MAX_POOL_COURSES} 門課上限", 409,
            )
        return self._succeed(
            request, wants_json, entries, groups,
            {"candidate_added": course_code},
        )


def _batch_course_codes(request: HttpRequest) -> list[str]:
    """Extract the batch course-code list from a form- or JSON-encoded POST.

    Form posts repeat the field (a multi-checkbox submission collected via
    ``request.POST.getlist("course_code")``); JSON posts send a
    ``course_codes`` array. Blank/whitespace-only entries are dropped and
    the original order is preserved — that order decides which course
    claims which fresh group's ``order`` index in
    ``CandidateBatchAddView``.
    """
    if "application/json" in (request.content_type or ""):
        try:
            body = json.loads(request.body.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            body = {}
        raw = body.get("course_codes") if isinstance(body, dict) else None
        raw_list = raw if isinstance(raw, list) else []
        return [str(c).strip() for c in raw_list if str(c or "").strip()]
    return [c.strip() for c in request.POST.getlist("course_code") if c and c.strip()]


class CandidateBatchAddView(_CandidatePoolEndpointBase):
    """POST /planner/candidates/batch-add/ — add many courses in one call.

    Shared by the F23 batch-page multi-select and the F26 future-plan-to-
    pool flow, so both funnel through the same pool-cap and idempotency
    rules ``CandidateAddView`` already enforces for a single course.

    Fields: repeated ``course_code`` (form —
    ``request.POST.getlist("course_code")``) or a JSON ``course_codes``
    array; ``next`` (optional same-origin redirect for form posts). An
    empty/all-blank list is rejected up front — 400 JSON / form banner —
    never a silent no-op and never a 500.

    Each newly added distinct code lands in its own fresh single-course
    group (mirrors ``CandidateAddView``: ``generate_group_id``, blank
    name, next ``order``). Every posted code is classified into exactly
    one outcome, never silently dropped:

    - ``added``: newly persisted this call
    - ``skipped_exists``: already anywhere in the pool (idempotent no-op)
    - ``skipped_enrolled``: already ENROLLED this term, so pooling it
      would break the pool/enrolled disjointness invariant
      (``CandidateAddView`` refuses the same course outright; a batch
      keeps going and reports this code apart from the ones it added)
    - ``skipped_full``: the pool already held ``MAX_POOL_COURSES`` distinct
      codes by the time this code's turn came (courses added earlier in
      the same call count against the cap, so a batch is filled up to the
      cap rather than rejected outright)
    - ``unknown``: no matching ``CourseRecord`` in the catalog

    Success (JSON) → ``{"ok": true, "groups": [...], "buckets": [...],
    "added": [...], "skipped_exists": [...], "skipped_enrolled": [...],
    "skipped_full": [...], "unknown": [...]}``. Success (form) → 302 to the
    validated ``next`` with
    ``?candidate_batch_added=<n_added>&candidate_batch_skipped=<n_not_added>``.
    """

    def post(self, request, *args, **kwargs):
        from apps.planner.models import CandidatePoolRecord

        wants_json = _candidate_wants_json(request)
        student_record = self._require_student(request, wants_json)
        if isinstance(student_record, HttpResponse):
            return student_record

        course_codes = _batch_course_codes(request)
        if not course_codes:
            return self._fail(request, wants_json, "沒有選取課程", 400)

        existing_codes = set(
            CourseRecord.objects.filter(code__in=course_codes)
            .values_list("code", flat=True)
        )
        # One query for the whole batch, read BEFORE the pool row is locked:
        # a code already ENROLLED this term must not enter the pool. The
        # entry would be filtered out of the visible chips (no chip, so no
        # 移除 button) while still consuming one of the MAX_POOL_COURSES
        # slots. Reachable from the F26 future-plan column button, which
        # posts a whole semester's codes including ones already taken.
        enrolled_codes = _enrolled_this_term_codes(
            student_record, course_codes,
        )

        added: list[str] = []
        skipped_exists: list[str] = []
        skipped_enrolled: list[str] = []
        skipped_full: list[str] = []
        unknown: list[str] = []

        with transaction.atomic():
            record, _created = (
                CandidatePoolRecord.objects.select_for_update().get_or_create(
                    student=student_record, defaults={"entries": []},
                )
            )
            entries = _normalized_pool_entries(record.entries)
            groups = normalize_groups(record.groups)
            distinct_codes = {e["code"] for e in entries}

            for code in course_codes:
                if code not in existing_codes:
                    unknown.append(code)
                    continue
                # Checked before the idempotent in-pool case, exactly like
                # CandidateAddView: an enrolled course is refused whatever
                # the pool currently looks like.
                if code in enrolled_codes:
                    skipped_enrolled.append(code)
                    continue
                if code in distinct_codes:
                    skipped_exists.append(code)
                    continue
                if len(distinct_codes) >= MAX_POOL_COURSES:
                    skipped_full.append(code)
                    continue
                group_id = _fresh_group_id(groups)
                next_order = max((g["order"] for g in groups), default=-1) + 1
                groups.append({"id": group_id, "name": "", "order": next_order})
                entries.append({"bucket": group_id, "code": code})
                distinct_codes.add(code)
                added.append(code)

            if added:
                record.entries = entries
                record.groups = groups
                record.save(update_fields=["entries", "groups", "updated_at"])

        if skipped_enrolled:
            logger.info(
                "candidate batch add skipped (already enrolled) "
                "student=%s courses=%s",
                getattr(student_record, "student_id", "?"),
                ",".join(skipped_enrolled),
            )
        if wants_json:
            return JsonResponse({
                "ok": True,
                "groups": groups,
                "buckets": _pool_buckets_payload(entries, groups),
                "added": added,
                "skipped_exists": skipped_exists,
                "skipped_enrolled": skipped_enrolled,
                "skipped_full": skipped_full,
                "unknown": unknown,
            })
        skipped_total = (
            len(skipped_exists)
            + len(skipped_enrolled)
            + len(skipped_full)
            + len(unknown)
        )
        return HttpResponseRedirect(_merge_query_params(
            _validated_next_url(request, reverse("planner:planner")),
            {
                "candidate_batch_added": str(len(added)),
                "candidate_batch_skipped": str(skipped_total),
            },
        ))


class CandidateRemoveView(_CandidatePoolEndpointBase):
    """POST /planner/candidates/remove/ — drop a course from the pool.

    Fields: ``course_code`` (required), ``bucket`` (optional — when
    omitted the code is removed from EVERY bucket), ``next`` (optional
    same-origin redirect). Removing an absent code is an idempotent
    no-op success, and the code is intentionally NOT validated against
    the catalog: a course deleted from the catalog must still be
    removable from the pool.
    """

    def handle(self, request, *, wants_json, student_record, course_code,
               bucket):
        from apps.planner.models import CandidatePoolRecord

        with transaction.atomic():
            record, _created = (
                CandidatePoolRecord.objects.select_for_update().get_or_create(
                    student=student_record, defaults={"entries": []},
                )
            )
            # Shared with the 直接選課 purge (_drop_from_candidate_pool): a
            # group is reclaimed only when it both lost an entry to this
            # removal AND has no surviving entry.
            entries, groups = _pool_without_code(record, course_code, bucket)
            record.entries = entries
            record.groups = groups
            record.save(update_fields=["entries", "groups", "updated_at"])
        # Problem B: remove returns the full ``groups`` list (like the
        # group-CRUD endpoints), not just ``buckets``. A user-created empty
        # group that this removal did NOT drain is kept server-side, but
        # ``buckets`` omits codeless groups — so the client rebuilding only
        # from ``buckets`` would drop that empty column until a reload. With
        # ``groups`` present the front-end merges via ``_mergePoolGroups`` and
        # the empty group survives.
        return self._succeed_group(
            request, wants_json, entries, groups,
            {"candidate_removed": course_code},
        )


class CandidateGroupCreateView(_CandidatePoolEndpointBase):
    """POST /planner/candidates/group/create/ — add an empty candidate group.

    Fields: ``name`` (optional, may be blank), ``next`` (optional
    same-origin redirect). Appends one group with a fresh opaque id, the
    posted name, and the next ``order``. Empty groups are allowed — a user
    builds a requirement bucket first, then moves courses into it.

    Success (JSON) → ``{"ok": true, "group": {id, name, order},
    "groups": [...all groups...], "buckets": [...]}``. Success (form) →
    302 with ``?group_created=<name-or-id>``.
    """

    def post(self, request, *args, **kwargs):
        from apps.planner.models import CandidatePoolRecord

        wants_json = _candidate_wants_json(request)
        student_record = self._require_student(request, wants_json)
        if isinstance(student_record, HttpResponse):
            return student_record

        name = _candidate_body_fields(request, "name")["name"]
        error: str | None = None
        new_group: dict | None = None
        with transaction.atomic():
            record, _created = (
                CandidatePoolRecord.objects.select_for_update().get_or_create(
                    student=student_record, defaults={"entries": []},
                )
            )
            entries = _normalized_pool_entries(record.entries)
            groups = normalize_groups(record.groups)
            # Problem C: cap the total group count (empty groups included) so
            # the JSON column and the rendered column list can't grow without
            # bound. The overlong-name guard lives in ``normalize_groups``.
            if len(groups) >= MAX_GROUPS:
                error = f"候選組已達 {MAX_GROUPS} 組上限，無法再新增"
            else:
                new_group = {
                    "id": _fresh_group_id(groups),
                    "name": name,
                    "order": max((g["order"] for g in groups), default=-1) + 1,
                }
                groups.append(new_group)
                groups = normalize_groups(groups)
                record.entries = entries
                record.groups = groups
                record.save(update_fields=["entries", "groups", "updated_at"])
        if error is not None:
            return self._fail(request, wants_json, error, 409)
        return self._succeed_group(
            request, wants_json, entries, groups,
            {"group_created": name or new_group["id"]},
            extra={"group": new_group},
        )


class CandidateGroupRenameView(_CandidatePoolEndpointBase):
    """POST /planner/candidates/group/rename/ — rename a candidate group.

    Fields: ``group_id`` (required), ``name`` (optional — a blank clears
    the name), ``next`` (optional same-origin redirect). An unknown
    ``group_id`` returns a user-visible error, never a 500: 404 JSON
    ``{"ok": false, "error": ...}`` / form 302 with ``?candidate_error=…``.

    Success (JSON) → ``{"ok": true, "groups": [...], "buckets": [...]}``;
    (form) → 302 with ``?group_renamed=<name-or-id>``.
    """

    def post(self, request, *args, **kwargs):
        from apps.planner.models import CandidatePoolRecord

        wants_json = _candidate_wants_json(request)
        student_record = self._require_student(request, wants_json)
        if isinstance(student_record, HttpResponse):
            return student_record

        fields = _candidate_body_fields(request, "group_id", "name")
        group_id, name = fields["group_id"], fields["name"]
        if not group_id:
            return self._fail(request, wants_json, "缺少組別代碼", 400)

        error: str | None = None
        with transaction.atomic():
            record, _created = (
                CandidatePoolRecord.objects.select_for_update().get_or_create(
                    student=student_record, defaults={"entries": []},
                )
            )
            entries = _normalized_pool_entries(record.entries)
            groups = normalize_groups(record.groups)
            target = next((g for g in groups if g["id"] == group_id), None)
            if target is None:
                error = f"找不到候選組: {group_id}"
            else:
                target["name"] = name
                groups = normalize_groups(groups)
                record.entries = entries
                record.groups = groups
                record.save(update_fields=["entries", "groups", "updated_at"])
        if error is not None:
            return self._fail(request, wants_json, error, 404)
        return self._succeed_group(
            request, wants_json, entries, groups,
            {"group_renamed": name or group_id},
        )


class CandidateGroupDeleteView(_CandidatePoolEndpointBase):
    """POST /planner/candidates/group/delete/ — remove a group, keep courses.

    Fields: ``group_id`` (required), ``next`` (optional). The group is
    removed; every course it held is re-homed into its own fresh
    single-course group (the same one-group-per-course default the add
    endpoint uses) so no candidate is dropped. Deleting an empty group
    just removes it. An unknown ``group_id`` returns a user-visible error,
    never a 500.

    Success (JSON) → ``{"ok": true, "groups": [...], "buckets": [...]}``;
    (form) → 302 with ``?group_deleted=<group_id>``.
    """

    def post(self, request, *args, **kwargs):
        from apps.planner.models import CandidatePoolRecord

        wants_json = _candidate_wants_json(request)
        student_record = self._require_student(request, wants_json)
        if isinstance(student_record, HttpResponse):
            return student_record

        group_id = _candidate_body_fields(request, "group_id")["group_id"]
        if not group_id:
            return self._fail(request, wants_json, "缺少組別代碼", 400)

        error: str | None = None
        with transaction.atomic():
            record, _created = (
                CandidatePoolRecord.objects.select_for_update().get_or_create(
                    student=student_record, defaults={"entries": []},
                )
            )
            entries = _normalized_pool_entries(record.entries)
            groups = normalize_groups(record.groups)
            if not any(g["id"] == group_id for g in groups):
                error = f"找不到候選組: {group_id}"
            else:
                groups = [g for g in groups if g["id"] != group_id]
                next_order = max(
                    (g["order"] for g in groups), default=-1,
                ) + 1
                # Re-home each orphaned course into its own new group.
                rehomed: dict[str, str] = {}
                for entry in entries:
                    if entry["bucket"] != group_id:
                        continue
                    new_id = _fresh_group_id(groups)
                    groups.append(
                        {"id": new_id, "name": "", "order": next_order},
                    )
                    next_order += 1
                    rehomed[entry["code"]] = new_id
                entries = [
                    {
                        "bucket": rehomed.get(e["code"], e["bucket"])
                        if e["bucket"] == group_id else e["bucket"],
                        "code": e["code"],
                    }
                    for e in entries
                ]
                entries = _normalized_pool_entries(entries)
                groups = normalize_groups(groups)
                record.entries = entries
                record.groups = groups
                record.save(update_fields=["entries", "groups", "updated_at"])
        if error is not None:
            return self._fail(request, wants_json, error, 404)
        return self._succeed_group(
            request, wants_json, entries, groups,
            {"group_deleted": group_id},
        )


class CandidateGroupMoveView(_CandidatePoolEndpointBase):
    """POST /planner/candidates/group/move/ — move a course to another group.

    Fields: ``code`` (required), ``target_group_id`` (required — must be an
    existing group of THIS student), ``next`` (optional). The course's
    ``entry.bucket`` is repointed at the target; if its source group is
    left empty it is reclaimed. Moving a course into the group it already
    sits in is an idempotent success.

    F25 write-side cap: the target may hold at most
    ``MAX_CANDIDATES_PER_SLOT`` (5) courses. A move that would push it over
    is rejected with user-visible feedback — 409 JSON
    ``{"ok": false, "error": ...}`` / form 302 with ``?candidate_error=…``
    — never silently dropped. Unknown ``code`` or ``target_group_id``
    returns 404 (JSON) / a form error banner, never a 500.

    Success (JSON) → ``{"ok": true, "groups": [...], "buckets": [...]}``;
    (form) → 302 with ``?candidate_moved=<code>``.
    """

    def post(self, request, *args, **kwargs):
        from apps.planner.models import CandidatePoolRecord

        wants_json = _candidate_wants_json(request)
        student_record = self._require_student(request, wants_json)
        if isinstance(student_record, HttpResponse):
            return student_record

        fields = _candidate_body_fields(request, "code", "target_group_id")
        code, target_group_id = fields["code"], fields["target_group_id"]
        if not code:
            return self._fail(request, wants_json, "缺少課程代碼", 400)
        if not target_group_id:
            return self._fail(request, wants_json, "缺少目標組別", 400)

        error: str | None = None
        status = 400
        with transaction.atomic():
            record, _created = (
                CandidatePoolRecord.objects.select_for_update().get_or_create(
                    student=student_record, defaults={"entries": []},
                )
            )
            entries = _normalized_pool_entries(record.entries)
            groups = normalize_groups(record.groups)
            group_ids = {g["id"] for g in groups}
            entry = next((e for e in entries if e["code"] == code), None)
            if entry is None:
                error, status = f"候選池沒有課程: {code}", 404
            elif target_group_id not in group_ids:
                error, status = f"找不到目標候選組: {target_group_id}", 404
            elif entry["bucket"] != target_group_id:
                target_count = sum(
                    1 for e in entries if e["bucket"] == target_group_id
                )
                if target_count >= MAX_CANDIDATES_PER_SLOT:
                    error, status = (
                        f"目標組已達 {MAX_CANDIDATES_PER_SLOT} 門課上限，"
                        "無法再加入", 409,
                    )
                else:
                    source_bucket = entry["bucket"]
                    entry["bucket"] = target_group_id
                    live = {e["bucket"] for e in entries}
                    if source_bucket not in live:
                        groups = [
                            g for g in groups if g["id"] != source_bucket
                        ]
            if error is None:
                entries = _normalized_pool_entries(entries)
                groups = normalize_groups(groups)
                record.entries = entries
                record.groups = groups
                record.save(update_fields=["entries", "groups", "updated_at"])
        if error is not None:
            return self._fail(request, wants_json, error, status)
        return self._succeed_group(
            request, wants_json, entries, groups,
            {"candidate_moved": code},
        )


class VersionSaveView(View):
    """POST endpoint that persists a UC-3 combination as a saved version.

    Body (JSON)::

        {"name": "方案 1", "course_codes": ["CSIE2030", "MATH2010"]}

    This is UC-3's previously-missing step 4: the React planner builds
    conflict-free combinations client-side, and this endpoint turns one
    of them into a ``TimetableVersionRecord`` so UC-4 compare, UC-5
    version history, and the my-schedules page have real data to show.

    Returns ``{"ok": true, "version_id": "...", ...}`` on success.
    Anonymous users get HTTP 403. Django's default CSRF protection
    applies — the front-end sends ``X-CSRFToken`` from the cookie.
    """

    http_method_names = ["post"]

    MAX_COURSES = 15

    def post(self, request, *args, **kwargs):
        student_record = _resolve_student_record(request)
        if student_record is None or not student_record.pk:
            return JsonResponse(
                {"ok": False, "error": "authentication required"},
                status=403,
            )

        try:
            body = json.loads(request.body.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            return JsonResponse(
                {"ok": False, "error": "invalid JSON body"}, status=400,
            )

        raw_codes = body.get("course_codes")
        if not isinstance(raw_codes, list) or not raw_codes:
            return JsonResponse(
                {"ok": False, "error": "course_codes must be a non-empty list"},
                status=400,
            )
        codes: list[str] = []
        for code in raw_codes:
            if not isinstance(code, str) or not code.strip():
                return JsonResponse(
                    {"ok": False, "error": "course_codes entries must be strings"},
                    status=400,
                )
            cleaned = code.strip()
            if cleaned not in codes:  # de-dup, keep order
                codes.append(cleaned)
        if len(codes) > self.MAX_COURSES:
            return JsonResponse(
                {"ok": False, "error": f"最多 {self.MAX_COURSES} 門課"},
                status=400,
            )
        valid = set(
            CourseRecord.objects.filter(code__in=codes).values_list(
                "code", flat=True,
            )
        )
        unknown = [c for c in codes if c not in valid]
        if unknown:
            return JsonResponse(
                {"ok": False, "error": f"未知課程代碼: {', '.join(unknown)}"},
                status=400,
            )

        raw_name = body.get("name")
        name = raw_name.strip()[:64] if isinstance(raw_name, str) else ""

        from apps.planner.models import TimetableVersionRecord

        with transaction.atomic():
            existing = (
                TimetableVersionRecord.objects
                .select_for_update()
                .filter(student=student_record)
            )
            existing_ids = set(existing.values_list("version_id", flat=True))
            n = len(existing_ids) + 1
            version_id = f"v{n}"
            while version_id in existing_ids:
                n += 1
                version_id = f"v{n}"
            record = TimetableVersionRecord.objects.create(
                student=student_record,
                version_id=version_id,
                name=name or f"方案 {n}",
                semester=current_semester.CODE,
                course_codes=codes,
                # First saved version becomes the active baseline so the
                # compare / edit-history pages have an anchor.
                is_active=not existing_ids,
            )
        return JsonResponse({
            "ok": True,
            "version_id": record.version_id,
            "name": record.name,
            "my_schedules_url": reverse("planner:my-schedules"),
            "compare_url": reverse("planner:compare"),
        })


# ---------------------------------------------------------------------------
# UC-10 — empty-slot recommendations
# ---------------------------------------------------------------------------


def _missing_bucket_lookup(student_record: StudentRecord | None) -> dict[str, str]:
    """Return ``{course_code: bucket_name}`` for graduation gaps.

    Iterates the missing courses surfaced by ``recommend_programs_for_student``
    and tags each one with the human-readable requirement name (e.g. "資工系
    必修", "通識核心") so empty-slot cards can show "補 {bucket} 缺口". On
    any failure (graduation config not seeded, anonymous demo student) we
    return an empty dict — the UC-10 page falls back to the category-only
    reason text without surfacing graduation data the student can't act on.
    """
    if student_record is None or not student_record.pk:
        return {}
    try:
        from apps.graduation.services import recommend_programs_for_student

        recs = recommend_programs_for_student(
            student_record, max_missing_courses=10,
        )
    except Exception:  # noqa: BLE001 — defensive against bad config
        return {}

    lookup: dict[str, str] = {}
    for rec in recs:
        bucket_name = (rec.name or "畢業需求").strip()
        for missing in rec.missing_courses:
            # First wins; if multiple buckets share the same code the
            # earliest (most-prioritized) rec gets credit so the label
            # stays stable across renders.
            lookup.setdefault(missing.code, bucket_name)
    return lookup


def _empty_slot_reason(course, missing_bucket_by_code: dict[str, str]) -> str:
    """Pick the single most informative "why" label for a UC-10 card.

    Precedence:
        1. Required-category courses ("主修必修") — direct graduation lever
        2. Missing-bucket match — student is short on that requirement
        3. Historical A+ rate above 30% — "sweet" elective signal
        4. Generic empty-slot fit fallback so every card has a label
    """
    bucket_name = missing_bucket_by_code.get(course.code, "")
    category_label = course.category_label()

    if category_label == "必修":
        return "主修必修"
    if bucket_name:
        return f"補 {bucket_name} 缺口"
    grade_dist = course.get_grade_dist()
    if grade_dist and grade_dist.a_plus_pct > 30:
        return "歷史 A+ 率高"
    return "符合空堂時段"


def _empty_slot_brief(course, missing_bucket_by_code: dict[str, str]) -> dict:
    """``_course_brief`` plus the per-card "why" reason string."""
    brief = _course_brief(course)
    brief["reason"] = _empty_slot_reason(course, missing_bucket_by_code)
    return brief


_CANDIDATE_BANNER_KEYS: tuple[str, ...] = ("candidate_added", "candidate_error")


def _candidate_next_path(request: HttpRequest) -> str:
    """Current path + query string minus the candidate banner params.

    Mirrors ``apps.courses.views._path_without_banner_params`` so the
    per-card 加入候選 forms on UC-10 round-trip back to this page without
    re-embedding the previous redirect's one-shot banner param.
    """
    params = request.GET.copy()
    for key in _CANDIDATE_BANNER_KEYS:
        params.pop(key, None)
    query = params.urlencode()
    return f"{request.path}?{query}" if query else request.path


class EmptySlotsView(MobileAwareView):
    """UC-10: course recommendations targeted at the student's empty slots."""

    template_name = "planner/empty_slots.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Period labels (1..10 + A..E) and current-term label feed both the
        # anonymous and the authenticated render path so the grid + heading
        # are consistent regardless of login state.
        context["semester_label"] = CURRENT_PLANNER_TERM
        context["period_labels"] = list(_PERIOD_LABELS)
        # ``next`` target for the per-card 加入候選 POST forms (F27/F29a).
        context["candidate_next"] = _candidate_next_path(self.request)
        student_record = _resolve_student_record(self.request)
        if student_record is None:
            context["empty_slots_payload"] = safe_json_for_script({"available": False})
            context["recommendations"] = []
            context["empty_slots"] = []
            return context

        planner = build_planner_for_student(student_record)
        empty_slots = empty_slots_for_student(planner.student)

        # Candidate pools, most relevant first, replacing the old
        # full-catalog scan (any catalog course touching any free period
        # passed — half-conflicting ones included — "ranked" by the
        # domain rating stub, i.e. effectively unranked):
        #   1. required-course gaps from the joined identities' real
        #      課程架構 links
        #   2. the structures' elective links (本系/學程 electives)
        #   3. 通識 filler
        # SlotRecommender now keeps only courses whose EVERY meeting
        # fits the free slots, so every card is a conflict-free add.
        from apps.core.models import StudentCourseEnrollmentRecord
        from apps.graduation.models import RequirementCourseRecord
        from domain.tools.slot_recommender import SlotRecommender

        taken_codes = set(
            StudentCourseEnrollmentRecord.objects
            .filter(student=student_record)
            .exclude(status=StudentCourseEnrollmentRecord.Status.DROPPED)
            .values_list("course__code", flat=True)
        )
        links = (
            RequirementCourseRecord.objects
            .filter(rule__requirement__student_identities__student=student_record)
            .values_list("course__code", "is_required")
        )
        required_gap_codes = {c for c, req in links if req} - taken_codes
        elective_link_codes = (
            {c for c, req in links if not req} - taken_codes - required_gap_codes
        )

        def _fitting(queryset) -> list:
            courses = course_records_to_domain(queryset.select_related("teacher"))
            recommender = SlotRecommender(course_catalog=courses)
            return recommender.recommend(planner.student, empty_slots)

        tier_required = _fitting(
            CourseRecord.objects.filter(code__in=required_gap_codes),
        )
        tier_elective = _fitting(
            CourseRecord.objects.filter(code__in=elective_link_codes),
        )
        picked_codes = (
            taken_codes
            | {c.code for c in tier_required}
            | {c.code for c in tier_elective}
        )
        tier_ge = _fitting(
            CourseRecord.objects
            .filter(category="ge")
            .exclude(code__in=picked_codes),
        )

        # Rank each tier by REAL review averages (the domain
        # ``get_avg_rating`` is a 0.0 stub), ties broken by code for a
        # stable page.
        from django.db.models import Avg, Q

        from apps.reviews.models import ReviewRecord

        candidate_codes = [
            c.code for tier in (tier_required, tier_elective, tier_ge)
            for c in tier
        ]
        rating_by_code = {
            row["course__code"]: row["avg"]
            for row in (
                ReviewRecord.objects
                .filter(course__code__in=candidate_codes, is_hidden=False)
                .values("course__code")
                .annotate(avg=Avg("rating", filter=Q(rating__gt=0)))
            )
        }

        def _rank(tier: list) -> list:
            return sorted(
                tier,
                key=lambda c: (-(rating_by_code.get(c.code) or 0.0), c.code),
            )

        _RECOMMENDATION_CAP = 30
        recommendations = (
            _rank(tier_required) + _rank(tier_elective) + _rank(tier_ge)
        )[:_RECOMMENDATION_CAP]

        # Build a {course_code: bucket_name} lookup so each card can
        # show "補 <bucket> 缺口" when the catalog course is what the
        # graduation tracker flagged as missing. Falls back to an empty
        # dict on any failure so a graduation-config gap never breaks
        # UC-10's primary surface.
        missing_bucket_by_code = _missing_bucket_lookup(student_record)

        recommendations_serialized = [
            _empty_slot_brief(course, missing_bucket_by_code)
            for course in recommendations
        ]
        empty_slots_serialized = [
            {"day": s.day, "period": s.period, "label": _slot_label(s.day, s.period)}
            for s in empty_slots
        ]

        # Build the occupied-slot map so the grid can show the student's
        # currently-enrolled courses alongside the empty slots. Without
        # this the grid showed only empty cells, so periods A-B occupied
        # by 環境永續發展 (or any other course) would render as blank.
        occupied = []
        for course in planner.student.enrolled_courses:
            for s in course.timeslots:
                occupied.append({
                    "day": s.day,
                    "period": s.period,
                    "code": course.code,
                    "name": course.name,
                })

        context["empty_slots"] = empty_slots_serialized
        context["recommendations"] = recommendations_serialized
        context["empty_slot_count"] = len(empty_slots)
        context["recommendation_count"] = len(recommendations)
        context["empty_slots_payload"] = safe_json_for_script(
            {
                "available": True,
                "empty_slots": empty_slots_serialized,
                "occupied_slots": occupied,
                "period_labels": list(_PERIOD_LABELS),
                "recommendations": recommendations_serialized,
            },
            ensure_ascii=False,
        )
        return context


# ---------------------------------------------------------------------------
# UC-14 — enrollment lottery simulation
# ---------------------------------------------------------------------------


def _probability_verdict(probability: float, sample_size: int) -> str:
    if sample_size == 0:
        return "no-data"
    if probability >= 0.7:
        return "safe"
    if probability >= 0.4:
        return "competitive"
    return "long-shot"


class SimulateView(MobileAwareView):
    """UC-14: per-course enrollment lottery probability."""

    template_name = "planner/simulate.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        student_record = _resolve_student_record(self.request)

        # Anonymous visitors get a login prompt like every other planner
        # page (this view previously rendered the jargon-laden empty
        # state with no way forward).
        if student_record is None or not student_record.pk:
            context["available"] = False
            context["report_rows"] = []
            context["report_count"] = 0
            context["simulate_payload"] = safe_json_for_script(
                {"available": False, "reports": []}, ensure_ascii=False,
            )
            return context
        context["available"] = True

        # Targets default to the union of the student's PLANNED + ENROLLED
        # courses — the "what's my chance for everything I'm trying to take"
        # answer. Override via ?course=<code> repeated.
        target_codes = self.request.GET.getlist("course")
        if not target_codes:
            target_codes = _student_enrolled_codes(student_record)

        # Scope the simulator's historical-data build to just the target
        # courses. The previous unscoped build counted applicants for
        # every CourseRecord (~13K on production) via an N+1 loop and
        # took 22 s. The whitelist keeps the work proportional to the
        # tens of courses actually being simulated. ``exclude_student``
        # keeps the viewer's own PLANNED/選課 rows out of the applicant
        # count so their own picks don't move the odds shown (F07-2).
        simulator = enrollment_simulator(
            course_codes=target_codes, exclude_student=student_record,
        )

        # 身分優先序 — resolve the courses required by the student's
        # identities so the simulator can boost their admission chance
        # (NTNU enrols identity-priority students in an earlier round).
        from apps.graduation.services import required_course_codes_for_student

        priority_codes: frozenset[str] = frozenset()
        if student_record is not None:
            priority_codes = required_course_codes_for_student(student_record)
        reports = simulator.simulate(target_codes, priority_codes=priority_codes)

        course_lookup = {
            r.code: r for r in CourseRecord.objects.filter(code__in=target_codes)
        }
        report_rows = []
        for r in reports:
            record = course_lookup.get(r.course_code)
            report_rows.append({
                "course_code": r.course_code,
                "course_name": record.display_name if record else r.course_code,
                "annotation": record.name_annotation if record else "",
                # Credits column on simulate.html used to render "—" because
                # the row dict literally lacked the key. Surface the real
                # value from CourseRecord so the table matches the rest of
                # the planner pages.
                "credits": record.credits if record else None,
                "probability": round(r.probability, 3),
                "probability_pct": int(round(r.probability * 100)),
                "sample_size": r.sample_size,
                "verdict": _probability_verdict(r.probability, r.sample_size),
            })

        context["report_rows"] = report_rows
        context["report_count"] = len(report_rows)
        # Spec step 1 inputs 課程清單 + 自己的身分; the identity half is
        # auto-resolved from the login, so surface it read-only for
        # transparency.
        context["identity_label"] = (
            f"{student_record.department} {student_record.grade} 年級"
        )
        context["simulate_payload"] = safe_json_for_script(
            {"available": True, "reports": report_rows},
            ensure_ascii=False,
        )
        return context


class EmailView(MobileAwareView):  # UC-15
    """Petition email template.

    The user-facing UC-15 happy path lives on the course-detail page
    (apps.reviews.views.CourseDetailView already wires up
    EmailTemplateGenerator into the petition modal). This stand-alone
    page is the printable / share-link view of the same generated
    body — handy if the student wants to copy-paste into Gmail
    outside the modal. We render whichever version the URL refers to
    and pick its first course as the petition target.
    """
    template_name = "planner/email.html"

    def get_context_data(self, **kwargs):
        from apps.planner.models import TimetableVersionRecord
        from domain.tools.email_template import EmailTemplateGenerator

        context = super().get_context_data(**kwargs)
        student_record = _resolve_student_record(self.request)
        version_id = self.kwargs.get("version_id", "")

        if student_record is None:
            context["available"] = False
            return context

        version = (
            TimetableVersionRecord.objects
            .filter(student=student_record, version_id=version_id)
            .first()
        )
        if version is None or not version.course_codes:
            context["available"] = False
            context["error"] = "找不到指定的課表版本，或該版本沒有課程。"
            return context

        target_code = version.course_codes[0]
        target_record = (
            CourseRecord.objects
            .select_related("teacher")
            .filter(code=target_code)
            .first()
        )
        if target_record is None or target_record.teacher is None:
            context["available"] = False
            context["error"] = f"課程 {target_code} 的任課教師資料不完整。"
            return context

        course_domain = course_record_to_domain(target_record)
        from domain.core.student import Student
        student_domain = Student(
            student_id=student_record.student_id,
            name=student_record.name,
            department=student_record.department,
            grade=student_record.grade,
            enrolled_courses=[],
        )

        generator = EmailTemplateGenerator()
        templates = generator.get_predefined_templates()
        primary = templates[0]
        subject = generator.apply_variables(
            primary.subject, course_domain, student_domain,
        )
        body = generator.apply_variables(
            primary.body, course_domain, student_domain,
        )
        mailto_url = generator.generate(course_domain, student_domain)

        context["available"] = True
        context["version_id"] = version_id
        context["student_name"] = student_record.name
        context["student_id"] = student_record.student_id
        context["course"] = target_record
        # The room for THIS term (the catalog column is only the
        # fallback), so the 加簽 letter does not send the student to the
        # room the course used last year.
        context["course_classroom"] = effective_classroom(target_record)
        # CourseRecord.teacher is a nullable FK — guard before deref so an
        # instructor-less course doesn't 500 the email-petition page.
        _t = target_record.teacher
        context["teacher_name"] = _t.name if _t else "未定教師"
        # Scraped NTNU courses carry a synthetic placeholder address
        # (<sha1>@scraped.ntnu.edu.tw) minted by import_data when the real
        # email isn't published. Showing that hash in the To: line reads
        # like a leftover variable, so blank it — the template degrades to
        # a name-only recipient.
        _email = _t.email if _t else ""
        _is_placeholder = "@scraped." in _email
        context["teacher_email"] = "" if _is_placeholder else _email
        context["subject"] = subject
        context["body"] = body
        # Drop the placeholder hash from the mailto recipient too, so the
        # "在 Mail 開啟" button opens a blank-recipient draft rather than
        # one addressed to <hash>@scraped.* . Demo courses keep their real
        # address and are unaffected.
        if _is_placeholder and _email:
            mailto_url = mailto_url.replace(_email, "", 1)
        context["mailto_url"] = mailto_url
        return context


def _category_label(category: str) -> str:
    return {
        "required": "必修",
        "elective": "選修",
        "ge": "通識",
    }.get(category, category or "—")


def _slot_summary_for_record(record, *, index=None) -> str:
    """Compact slot string for a CourseRecord row, for the current term."""
    day_map = {1: "一", 2: "二", 3: "三", 4: "四", 5: "五", 6: "六", 7: "日"}
    parts = []
    for ts in effective_timeslots(record, index=index):
        day = ts.get("day")
        period_code = ts.get("period_code") or ts.get("period")
        if day is None or period_code is None:
            continue
        parts.append(f"週{day_map.get(day, day)}{period_code}")
    return " · ".join(parts) if parts else "—"


def _slot_summary_for_domain(course) -> str:
    """Compact slot string for a domain course row."""
    day_map = {1: "一", 2: "二", 3: "三", 4: "四", 5: "五", 6: "六", 7: "日"}
    parts = [
        f"週{day_map.get(slot.day, slot.day)}{slot.period_code or slot.period}"
        for slot in course.timeslots
    ]
    return " · ".join(parts) if parts else "—"


def _resolve_enrolled_rows(student_record):
    """The student's current-term PLANNED+ENROLLED rows, joined with CourseRecord.

    Backs the my-schedules grid, its 本學期 credit totals and its conflict
    pairs, so it must return exactly the set ``_student_enrolled_codes``
    and ``DropView`` operate on (P18). Past terms belong in the 歷年學期
    section below, which reads every past-term row separately.
    """
    from apps.core.models import StudentCourseEnrollmentRecord
    rows = (
        StudentCourseEnrollmentRecord.objects
        .filter(
            student=student_record,
            semester=current_semester.CODE,
            status__in=[
                StudentCourseEnrollmentRecord.Status.PLANNED,
                StudentCourseEnrollmentRecord.Status.ENROLLED,
            ],
        )
        .select_related("course__teacher")
    )
    return list(rows)


def _semester_sort_key(semester: str) -> tuple[int, int]:
    """``"113-2"`` -> ``(113, 2)``; an unparseable code sorts oldest.

    String ordering is wrong for these codes — ``"99-1"`` sorts after
    ``"113-2"`` but is seven years older — so 歷年學期 has to compare and
    sort them numerically. A code the parser rejects is data this view
    cannot place on the timeline; it is logged and sorted to the bottom
    rather than crashing the page or being dropped silently.
    """
    try:
        return current_semester.parse_code(semester)
    except ValueError:
        logger.warning(
            "Enrollment row carries an unparseable semester %r; 歷年學期 "
            "cannot order it and lists it last",
            semester,
        )
        return (-1, -1)


def _resolve_past_term_rows(student_record):
    """Every enrollment row of a term already behind us, whatever its status.

    The 歷年學期 panel used to read COMPLETED rows alone, and that made the
    page go blank the morning after a term rollover. 當前課表 is
    current-term scoped (P18), so last term's rows correctly leave the
    grid; but nothing in the repo ever moved an ENROLLED row to COMPLETED
    (that is what the ``close_term`` command now does), so the panel had
    nothing to show and rendered 尚無歷史學期紀錄 for a student whose rows
    were all still in the database.

    Reading every status makes the panel true whether or not an operator
    has run ``close_term`` yet. Future-term rows (F26 plans) are NOT past
    and stay out.
    """
    from apps.core.models import StudentCourseEnrollmentRecord
    rows = (
        StudentCourseEnrollmentRecord.objects
        .filter(student=student_record)
        .exclude(semester=current_semester.CODE)
        .select_related("course")
    )
    return [
        row for row in rows
        if _semester_sort_key(row.semester) < current_semester.TUPLE
    ]


def _grid_cells_from_courses(domain_courses) -> dict:
    """Build the {day: {period: {course_name, is_conflict}}} grid map.

    Used by MySchedulesView to render the big timetable server-side.
    """
    cells: dict[tuple[int, int], dict] = {}
    for i, course in enumerate(domain_courses):
        for slot in course.timeslots:
            if slot.day < 1 or slot.day > 5:
                continue
            key = (slot.day, slot.period)
            if key in cells:
                cells[key]["is_conflict"] = True
                cells[key]["names"].append(course.name)
            else:
                cells[key] = {
                    "course_code": course.code,
                    "course_name": course.name,
                    "names": [course.name],
                    "color_index": i % 5,
                    "is_conflict": False,
                }
    return cells


def _grid_rows_from_cells(cells: dict, days, period_labels) -> list[dict]:
    """Flatten the cell map into ``[{label, period, cells: [...]}]`` rows.

    ``_grid_cells_from_courses`` keys on the ``(day, period)`` tuple, which a
    Django template cannot look up, so the big timetable had no renderable
    shape and my_schedules.html showed an empty 當前課表 card (P17). One row
    per period with a fixed-width day list (``None`` where nothing meets)
    renders with a plain nested ``{% for %}``; the cell dicts are passed
    through untouched so the conflict marking and colour index computed
    above survive into the markup.

    Row N carries domain period N (1..10 then A..E == 11..15), the same
    label-index-to-period mapping the UC-10 grid uses client-side.
    """
    rows = []
    for period, label in enumerate(period_labels, start=1):
        rows.append({
            "period": period,
            "label": label,
            "cells": [
                dict(cells[(day, period)], day=day)
                if (day, period) in cells else None
                for day in days
            ],
        })
    return rows


class MySchedulesView(MobileAwareView):  # supporting
    """UC-5 supporting — overview of student's saved timetable versions.

    Replaces a fully-hardcoded mock (5 fake courses, 4 fake "方案 A/B/C/D",
    4 fake past semesters) with live data from
    StudentCourseEnrollmentRecord + TimetableVersionRecord.
    """
    template_name = "planner/my_schedules.html"

    def get_context_data(self, **kwargs):
        from apps.planner.models import TimetableVersionRecord

        context = super().get_context_data(**kwargs)
        student_record = _resolve_student_record(self.request)

        if student_record is None:
            context["available"] = False
            context["enrolled_courses"] = []
            context["grid_cells"] = {}
            context["grid_days"] = list(range(1, 6))
            context["grid_periods"] = list(range(1, 16))
            context["period_labels"] = _PERIOD_LABELS
            context["grid_rows"] = _grid_rows_from_cells(
                {}, context["grid_days"], _PERIOD_LABELS,
            )
            context["saved_versions"] = []
            context["stats"] = {}
            return context

        enrollment_rows = _resolve_enrolled_rows(student_record)
        # One term index for the whole page: the grid, the conflict pairs
        # and the per-row 時段 column must all read the same schedule.
        term_index = current_term_index([row.course for row in enrollment_rows])
        domain_courses = [
            course_record_to_domain(row.course, index=term_index)
            for row in enrollment_rows
        ]

        # Compute conflict pairs over the current schedule.
        conflict_codes: set[str] = set()
        for i in range(len(domain_courses)):
            for j in range(i + 1, len(domain_courses)):
                if domain_courses[i].conflicts(domain_courses[j]):
                    conflict_codes.add(domain_courses[i].code)
                    conflict_codes.add(domain_courses[j].code)

        # Per-row table data.
        enrolled_rows = []
        for row in enrollment_rows:
            course = row.course
            slot_label = _slot_summary_for_record(course, index=term_index)
            avg_rating = 0.0  # placeholder until reviews-driven rating lands
            enrolled_rows.append({
                "code": course.code,
                "name": course.display_name,
                "annotation": course.name_annotation,
                "teacher": course.teacher.name if course.teacher else "—",
                "category": _category_label(course.category),
                "credits": course.credits,
                "slot_label": slot_label,
                "avg_rating": avg_rating,
                "is_conflict": course.code in conflict_codes,
                "status": row.status,
            })

        # Category breakdown.
        by_category: dict[str, dict[str, int]] = {}
        for row in enrollment_rows:
            label = _category_label(row.course.category)
            entry = by_category.setdefault(label, {"count": 0, "credits": 0})
            entry["count"] += 1
            entry["credits"] += row.course.credits

        stats = {
            "total_courses": len(enrollment_rows),
            "total_credits": sum(r.course.credits for r in enrollment_rows),
            "by_category": by_category,
            "conflict_count": len(conflict_codes),
        }

        # Saved versions.
        #
        # The naive shape of this loop issued one CourseRecord query
        # per saved version (``filter(code__in=v.course_codes)`` inside
        # the loop). At ~10 saved versions per student that is ~10
        # extra queries per page render. Pre-fetch every referenced
        # CourseRecord in one round trip and resolve credits from the
        # in-memory dict instead.
        versions = list(
            TimetableVersionRecord.objects
            .filter(student=student_record)
            .order_by("-updated_at")
        )
        all_version_codes = {
            code for v in versions for code in (v.course_codes or [])
        }
        courses_by_code = {
            c.code: c
            for c in CourseRecord.objects
            .filter(code__in=all_version_codes)
            .select_related("teacher")
        }
        saved_versions = []
        for v in versions:
            version_credits = sum(
                courses_by_code[code].credits
                for code in (v.course_codes or [])
                if code in courses_by_code
            )
            saved_versions.append({
                "version_id": v.version_id,
                "course_count": len(v.course_codes),
                "credits": version_credits,
                "is_active": v.is_active,
                "updated_at": v.updated_at,
            })

        # Past semesters — every row of every finished term, grouped by
        # semester, NOT just the COMPLETED ones. A term that has ended
        # but has not been closed by ``close_term`` still carries
        # ENROLLED rows; they left the grid with the term scoping, so if
        # they are not surfaced here the student sees nothing at all.
        # Real GPA tracking lives in a future Grade record type; for now
        # we surface the credit totals so the section is real even if
        # rating data lags.
        from apps.core.models import StudentCourseEnrollmentRecord
        status_choices = StudentCourseEnrollmentRecord.Status
        past_semesters: dict[str, dict[str, int]] = {}
        for row in _resolve_past_term_rows(student_record):
            entry = past_semesters.setdefault(row.semester, {
                "count": 0, "credits": 0,
                "pending": 0, "dropped": 0, "planned": 0,
            })
            if row.status == status_choices.DROPPED:
                entry["dropped"] += 1
                continue
            if row.status == status_choices.PLANNED:
                # Planned but never enrolled in a term that is over: the
                # student did not take it, so it earns no credit here.
                entry["planned"] += 1
                continue
            # COMPLETED, plus the ENROLLED rows a finished term left
            # behind — the student sat the course either way. Only
            # ENROLLED is flagged 尚未結算, so the panel never claims a
            # completion the database has not recorded.
            entry["count"] += 1
            entry["credits"] += (
                row.credits_earned
                if row.credits_earned is not None
                else row.course.credits
            )
            if row.status == status_choices.ENROLLED:
                entry["pending"] += 1

        past_rows = []
        for semester, vals in sorted(
            past_semesters.items(),
            key=lambda item: _semester_sort_key(item[0]),
            reverse=True,
        ):
            notes = []
            if vals["count"]:
                notes.append(f"{vals['count']} 門 · {vals['credits']} 學分")
            if vals["pending"]:
                notes.append(f"{vals['pending']} 門尚未結算")
            if vals["dropped"]:
                notes.append(f"{vals['dropped']} 門已退選")
            if vals["planned"]:
                notes.append(f"{vals['planned']} 門未選課")
            past_rows.append({"semester": semester, "notes": notes, **vals})

        # Grid cells.
        grid_cells = _grid_cells_from_courses(domain_courses)

        # F05 one-shot apply-result flash (set by ApplyVersionView). Popped
        # so it shows exactly once, then enriched with course names for the
        # banner.
        apply_flash = self.request.session.pop(APPLY_RESULT_SESSION_KEY, None)
        apply_result = None
        if apply_flash:
            flash_codes = [
                *apply_flash.get("applied", []),
                *apply_flash.get("already", []),
            ]
            names = {
                c.code: c.name
                for c in CourseRecord.objects.filter(code__in=flash_codes)
            }
            apply_result = {
                "error": apply_flash.get("error"),
                "applied": [
                    {"code": c, "name": names.get(c, c)}
                    for c in apply_flash.get("applied", [])
                ],
                "already": [
                    {"code": c, "name": names.get(c, c)}
                    for c in apply_flash.get("already", [])
                ],
                "rejected": apply_flash.get("rejected", []),
            }
        context["apply_result"] = apply_result

        context["available"] = True
        context["enrolled_courses"] = enrolled_rows
        context["saved_versions"] = saved_versions
        context["past_semesters"] = past_rows
        context["stats"] = stats
        context["grid_cells"] = grid_cells
        context["grid_days"] = list(range(1, 6))
        context["grid_periods"] = list(range(1, 16))
        context["period_labels"] = _PERIOD_LABELS
        # Template-renderable view of the same cells (P17) — the tuple-keyed
        # map above stays for callers that want the raw lookup.
        context["grid_rows"] = _grid_rows_from_cells(
            grid_cells, context["grid_days"], _PERIOD_LABELS,
        )
        return context


class BatchAddView(MobileAwareView):  # supporting
    """Bulk add courses from the catalog into the candidate pool.

    Replaces the hardcoded mock toolbar with the real catalog
    (filtered to courses not yet on the student's schedule) and a
    live conflict flag per row. The 篩選 dropdown row is the same
    machinery as UC-1 search (``apply_catalog_filters`` /
    ``build_filter_selects``), so 系所/類型/學分/評分/A+ 率/負擔/學校
    behave identically on both pages.

    Rows are paginated (30 per page) — the unpaginated list rendered
    every addable course in one page (~34000px tall on production),
    which was unusable on phones. ``total_count`` /
    ``non_conflict_count`` stay computed over the FULL filtered set so
    the header keeps showing real totals regardless of the current
    page.
    """
    template_name = "planner/batch_add.html"

    PAGE_SIZE = 30

    FILTER_PARAMS = (
        "department", "category", "credits", "min_rating",
        "min_a_plus_pct", "max_workload", "school",
    )

    def get_context_data(self, **kwargs):
        from urllib.parse import urlencode

        from django.core.paginator import Paginator

        from apps.courses.views import (
            _annotated_courses_with_stats,
            apply_catalog_filters,
            build_filter_selects,
        )

        context = super().get_context_data(**kwargs)
        student_record = _resolve_student_record(self.request)

        if student_record is None:
            context["available"] = False
            context["rows"] = []
            context["total_count"] = 0
            context["page_obj"] = None
            return context

        # Only this term's PLANNED/ENROLLED count as "already on the
        # schedule" — the same set EnrollView, DropView and the UC-1
        # search page read. Filtering on every status regardless used to
        # hide DROPPED/COMPLETED courses here while the search page and
        # 直接選課 both still let the student re-add them directly, which
        # made this page silently disagree with the rest of the app about
        # what "already taken" means. Dropping the semester clause on top
        # of that removed a course finished in a past term from the
        # addable catalog, so it could never be retaken from this page.
        already_codes = set(_student_enrolled_codes(student_record))

        # Hydrate the student's existing courses for conflict checks.
        from apps.planner.services import _student_with_enrollments
        student = _student_with_enrollments(student_record)
        existing_domain_courses = list(student.enrolled_courses)

        # The catalog comes from the shared UC-1 pipeline: domain
        # courses plus the per-code stats dict that backs the rating /
        # A+ / workload filters and the 人數 column. Only courses the
        # student isn't already on are addable.
        domain_courses, course_stats = _annotated_courses_with_stats()
        params = {
            key: (self.request.GET.get(key) or "").strip()
            for key in self.FILTER_PARAMS
        }
        addable = [c for c in domain_courses if c.code not in already_codes]
        filtered = sorted(
            apply_catalog_filters(addable, params, course_stats),
            key=lambda c: c.code,
        )

        rows = []
        for course in filtered:
            stats = course_stats.get(course.code, {})
            is_conflict = any(
                course.conflicts(existing)
                for existing in existing_domain_courses
            )
            rows.append({
                "code": course.code,
                "name": course.name,
                "annotation": stats.get("annotation", ""),
                "teacher": course.teacher.name,
                "credits": course.credits,
                "category": course.category_label(),
                "slot_label": _slot_summary_for_domain(course),
                "capacity": stats.get("capacity", 0),
                "enrolled": stats.get("enrolled", 0),
                "is_conflict": is_conflict,
            })

        # Paginate AFTER computing the totals: the header text
        # (顯示 X 門可加入課程 · 不衝堂 Y 門) must reflect the whole
        # addable set, not just the slice on screen. ``get_page``
        # clamps junk / out-of-range page numbers to a valid page
        # instead of raising.
        paginator = Paginator(rows, self.PAGE_SIZE)
        page_obj = paginator.get_page(self.request.GET.get("page"))

        active_filters = {k: v for k, v in params.items() if v}
        # 直接選課 posts ``next`` back here; carry the active filters
        # and the current page so the redirect lands on the list the
        # student was looking at. Page 1 with no filters stays a bare
        # URL (pinned by tests).
        next_params = dict(active_filters)
        if page_obj.number > 1:
            next_params["page"] = page_obj.number
        # Pagination links re-emit the filters plus any enroll banner
        # params; the page number itself is appended per-link in the
        # template.
        banner_params = {
            key: self.request.GET[key]
            for key in ("enrolled", "enroll_error")
            if self.request.GET.get(key)
        }

        context["available"] = True
        context["rows"] = rows
        context["page_obj"] = page_obj
        context["total_count"] = len(rows)
        context["non_conflict_count"] = sum(
            1 for r in rows if not r["is_conflict"]
        )
        context["filter_selects"] = build_filter_selects(params)
        context["next_query"] = urlencode(next_params)
        context["page_querystring"] = urlencode(
            {**active_filters, **banner_params},
        )
        return context


class ConflictResolverView(MobileAwareView):  # supporting
    """Browse alternate sections for a conflicting course pair.

    Resolves the student's currently-conflicting courses from the live
    schedule, then surfaces alternatives:
      - same-name courses with a different teacher
      - same-name courses with different timeslots
      - same teacher in a different time

    The previous mock showed a hardcoded "機器學習 vs 資料結構" pair
    with three tabs of fake alternatives.
    """
    template_name = "planner/conflict_resolver.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        student_record = _resolve_student_record(self.request)

        if student_record is None:
            context["available"] = False
            context["conflict_pairs"] = []
            return context

        enrollment_rows = _resolve_enrolled_rows(student_record)
        domain_courses = course_records_to_domain(
            row.course for row in enrollment_rows
        )

        # Find conflict pairs.
        pair_data = []
        for i in range(len(domain_courses)):
            for j in range(i + 1, len(domain_courses)):
                a, b = domain_courses[i], domain_courses[j]
                if not a.conflicts(b):
                    continue
                clash_slot = None
                for sa in a.timeslots:
                    for sb in b.timeslots:
                        if sa.overlaps(sb):
                            clash_slot = sa
                            break
                    if clash_slot:
                        break
                # Alternatives: other courses with the same name but
                # different teacher OR different times.
                alts_for_a = _alternates_for(a)
                alts_for_b = _alternates_for(b)
                a_teacher = a.teacher.name if a.teacher else ""
                b_teacher = b.teacher.name if b.teacher else ""
                pair_data.append({
                    "a": {"code": a.code, "name": a.name, "teacher": a_teacher},
                    "b": {"code": b.code, "name": b.name, "teacher": b_teacher},
                    "day_label": _DAY_LABEL_FOR_RESOLVER.get(
                        clash_slot.day, "?",
                    ) if clash_slot else "",
                    "period_label": (
                        clash_slot.period_code or str(clash_slot.period)
                    ) if clash_slot else "",
                    "alternatives_a": alts_for_a,
                    "alternatives_b": alts_for_b,
                })

        context["available"] = True
        context["conflict_pairs"] = pair_data
        return context


_DAY_LABEL_FOR_RESOLVER = {1: "一", 2: "二", 3: "三", 4: "四", 5: "五"}
_PERIOD_LABELS = [
    "1", "2", "3", "4", "5", "6", "7", "8", "9", "10",
    "A", "B", "C", "D", "E",
]


def _alternates_for(course, limit: int = 5) -> list[dict]:
    """Courses sharing the same name but different (teacher, timeslots)."""
    matches = list(
        CourseRecord.objects
        .filter(name=course.name)
        .exclude(code=course.code)
        .select_related("teacher")[:limit]
    )
    index = current_term_index(matches)
    return [
        {
            "code": m.code,
            "teacher": m.teacher.name if m.teacher else "—",
            "slot_label": _slot_summary_for_record(m, index=index),
            "capacity": m.capacity,
        }
        for m in matches
    ]
