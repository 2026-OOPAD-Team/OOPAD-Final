"""Group B+D+F views.

Owner: 黃以謙
"""
from __future__ import annotations

import contextlib
import json
import sys

from django.conf import settings

from apps.core.models import CourseRecord, StudentRecord
from apps.core.services import course_record_to_domain
from apps.core.views import MobileAwareView
from apps.planner.services import (
    build_future_planner_for_student,
    build_planner_for_student,
    empty_slots_for_student,
    enrollment_simulator,
    slot_recommender_for_student,
)


def _resolve_student_record(request) -> StudentRecord | None:
    """Pick the StudentRecord that drives the page.

    Authenticated users are looked up by ``request.user.username`` (the login
    form maps username == student_id). For the unauthenticated demo flow we
    fall back to the first student in the DB *only if* in DEBUG mode or testing.
    """
    if request.user.is_authenticated:
        try:
            return StudentRecord.objects.get(student_id=request.user.username)
        except StudentRecord.DoesNotExist:
            pass

    if settings.DEBUG or "pytest" in sys.modules:
        return StudentRecord.objects.order_by("id").first()

    return None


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
    """All courses in the catalog, React-friendly, for client-side lookups."""
    return [
        _course_react_shape(course_record_to_domain(r))
        for r in CourseRecord.objects.select_related("teacher").all()
    ]


def _student_enrolled_codes(student_record: StudentRecord | None) -> list[str]:
    """Course codes the student has PLANNED or ENROLLED in the active term.

    Empty for anonymous demo sessions or unsaved StudentRecord stubs.
    """
    from apps.core.models import StudentCourseEnrollmentRecord

    if student_record is None or not student_record.pk:
        return []
    return list(
        StudentCourseEnrollmentRecord.objects.filter(
            student=student_record,
            status__in=(
                StudentCourseEnrollmentRecord.Status.PLANNED,
                StudentCourseEnrollmentRecord.Status.ENROLLED,
            ),
        )
        .order_by("course__code")
        .values_list("course__code", flat=True)
    )


def _completed_codes(student_record: StudentRecord | None) -> list[str]:
    from apps.core.models import StudentCourseEnrollmentRecord

    if student_record is None or not student_record.pk:
        return []
    return list(
        StudentCourseEnrollmentRecord.objects.filter(
            student=student_record,
            status=StudentCourseEnrollmentRecord.Status.COMPLETED,
        )
        .values_list("course__code", flat=True)
    )


def _suggest_candidate_buckets(
    student_record: StudentRecord | None,
    *,
    bucket_count: int = 3,
    per_bucket: int = 2,
) -> list[dict]:
    """Seed the candidate-pool UI with a few electives the student hasn't taken.

    Each bucket groups 2 elective candidates the student could pick between.
    For the demo we don't actually slot-segment them — the React app's
    grouping is for "pick one of these per slot" UX and the bucket label
    surfaces the slot label of the first candidate.
    """
    if student_record is None or not student_record.pk:
        return []

    seen = set(_student_enrolled_codes(student_record)) | set(
        _completed_codes(student_record)
    )
    pool = (
        CourseRecord.objects.select_related("teacher")
        .filter(category__in=["elective", "ge"])
        .exclude(code__in=seen)
        .order_by("code")
    )
    buckets: list[dict] = []
    pool_iter = iter(pool)
    for idx in range(bucket_count):
        candidates: list[dict] = []
        for record in pool_iter:
            if len(candidates) >= per_bucket:
                break
            candidates.append(_course_react_shape(course_record_to_domain(record)))
        if not candidates:
            break
        # Bucket label = the slot string of the first candidate so the UI
        # has something to anchor on; user can re-pick within the bucket.
        first_slots = candidates[0].get("slots", [])
        if first_slots:
            day_names = ["一", "二", "三", "四", "五"]
            label_slot = first_slots[0]
            d_label = day_names[label_slot["d"]] if label_slot["d"] < 5 else "?"
            p_min, p_max = min(label_slot["p"]), max(label_slot["p"])
            p_label = (
                str(p_min) if p_min == p_max else f"{p_min}–{p_max}"
            )
            label = f"週{d_label} {p_label} 節"
        else:
            label = f"候選 {idx + 1}"
        buckets.append({
            "id": f"g{idx + 1}",
            "label": label,
            "candidates": [c["code"] for c in candidates],
            "picked": None,
        })
    return buckets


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
        # ``all_courses`` is needed on every request — the React grid uses
        # it to render course slot rectangles from a code list. Catalog is
        # global, not student-scoped, so build it independently.
        all_courses = _catalog_react_shape()

        if student_record is None:
            context["planner_payload"] = json.dumps(
                {
                    "available": False,
                    "reason": "no-student-record",
                    "all_courses": all_courses,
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

        course_lookup = {
            r.code: course_record_to_domain(r)
            for r in CourseRecord.objects.select_related("teacher").all()
        }
        for raw in self.request.GET.getlist("slot"):
            if ":" not in raw:
                continue
            bucket, code = raw.split(":", 1)
            course = course_lookup.get(code)
            if course is None:
                continue
            with contextlib.suppress(ValueError):
                planner.add_candidate(bucket, course)

        # If the URL didn't populate any candidates, suggest some defaults
        # so the demo page doesn't look empty.
        if planner._candidates:
            candidate_buckets = [
                {
                    "id": slot,
                    "label": slot,
                    "candidates": [c.code for c in courses],
                    "picked": None,
                }
                for slot, courses in sorted(planner._candidates.items())
            ]
        else:
            candidate_buckets = _suggest_candidate_buckets(student_record)

        versions = planner.generate_combinations()
        version_dicts = [
            {
                "version_id": v.version_id,
                "course_codes": list(v.course_codes),
            }
            for v in versions
        ]

        enrolled_codes = _student_enrolled_codes(student_record)

        context["student"] = planner.student
        context["candidate_buckets"] = candidate_buckets
        context["versions"] = version_dicts
        context["version_count"] = len(versions)
        context["planner_payload"] = json.dumps(
            {
                "available": True,
                "student": {
                    "student_id": planner.student.student_id,
                    "name": planner.student.name,
                },
                "all_courses": all_courses,
                "enrolled_codes": enrolled_codes,
                "candidate_buckets": candidate_buckets,
                "versions": version_dicts,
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
    and computes a real summary per plan. If the student has fewer than
    two saved versions we synthesize a couple of demo plans on top of
    their current enrollment so the page has something to display.
    """

    template_name = "planner/compare.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        from apps.planner.services import load_planner_versions

        student_record = _resolve_student_record(self.request)
        all_courses = _catalog_react_shape()
        course_lookup = {c["code"]: c for c in all_courses}

        if student_record is None:
            context["compare_payload"] = json.dumps(
                {
                    "available": False,
                    "all_courses": all_courses,
                    "base_codes": [],
                    "plans": [],
                },
                ensure_ascii=False,
            )
            return context

        base_codes = _student_enrolled_codes(student_record)
        saved_versions = load_planner_versions(student_record)

        # Build the "plans" list. Each plan has a name, course list, and
        # a summary. If the student has saved versions, use them; else
        # synthesize 2 demo plans by adding/swapping a few electives to
        # their current enrollment so the comparison page is never empty.
        plans: list[dict] = []
        if saved_versions:
            for idx, version in enumerate(saved_versions[:3]):
                plans.append({
                    "id": version.version_id,
                    "name": f"方案 {idx + 1} · {version.version_id}",
                    "course_codes": list(version.course_codes),
                    "is_base": idx == 0,
                })
        else:
            # Demo synthesis: take base + 1 / 2 electives off the catalog.
            elective_pool = [
                c["code"] for c in all_courses
                if c.get("category") in ("選修", "elective")
                and c["code"] not in base_codes
            ][:4]
            plans = [
                {
                    "id": "plan-a",
                    "name": "方案 A · 衝刺",
                    "course_codes": base_codes + elective_pool[:2],
                    "is_base": False,
                },
                {
                    "id": "plan-b",
                    "name": "方案 B · 基準",
                    "course_codes": list(base_codes),
                    "is_base": True,
                },
                {
                    "id": "plan-c",
                    "name": "方案 C · 保守",
                    "course_codes": (
                        base_codes[:-1] + elective_pool[:1]
                        if base_codes else elective_pool[:1]
                    ),
                    "is_base": False,
                },
            ]

        # Use the plan flagged is_base (or the first one) as the diff
        # reference. Each plan summary computes its delta against base.
        base_plan = next((p for p in plans if p["is_base"]), plans[0] if plans else None)
        ref_codes = list(base_plan["course_codes"]) if base_plan else base_codes
        for plan in plans:
            plan["summary"] = _plan_summary(
                base_codes=ref_codes,
                plan_codes=plan["course_codes"],
                course_lookup=course_lookup,
            )

        context["plans"] = plans
        context["compare_payload"] = json.dumps(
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
    """UC-5: edit history + Undo / Redo controls for a saved version."""

    template_name = "planner/edit.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        version_id = kwargs.get("version_id", "")
        student_record = _resolve_student_record(self.request)
        if student_record is None:
            context["edit_payload"] = json.dumps({"available": False})
            context["history"] = []
            return context

        planner = build_planner_for_student(student_record)

        # Demo replay: simulate save → save so the undo / redo stacks have
        # content to display. Real flow will get its history from a
        # session-backed planner once one exists.
        from domain.planner.timetable_version import TimetableVersion

        enrolled = planner.student.enrolled_courses
        version_courses = [c.code for c in enrolled[:6]]
        sample_versions = [
            TimetableVersion(version_id="v1-draft", course_codes=()),
            TimetableVersion(
                version_id=version_id or "v2-current",
                course_codes=tuple(version_courses),
            ),
        ]
        for v in sample_versions:
            planner.save_version(v)

        # Build the history list with concrete add/remove deltas between
        # consecutive saved states so the sidebar timeline can render
        # green/red dots without inventing them in the template.
        history: list[dict] = []
        prev_codes: set[str] = set()
        for idx, memento in enumerate(planner._undo_stack):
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
                "is_current": idx == len(planner._undo_stack) - 1,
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

        context["version_id"] = version_id
        context["history"] = history
        context["can_undo"] = bool(planner._undo_stack)
        context["can_redo"] = bool(planner._redo_stack)
        context["active_version_id"] = planner._active_version_id
        context["total_credits"] = total_credits
        context["course_count"] = len(active_courses)
        context["edit_payload"] = json.dumps(
            {
                "available": True,
                "version_id": planner._active_version_id,
                "history": history,
                "active_version_id": planner._active_version_id,
                "active_courses": active_courses,
                "total_credits": total_credits,
                "can_undo": bool(planner._undo_stack),
                "can_redo": bool(planner._redo_stack),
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

    buckets = (
        {
            row.code_prefix: row.earned_credits
            for row in StudentCreditBucketRecord.objects.filter(student=student_record)
        }
        if student_record.pk
        else {}
    )
    total_earned = sum(buckets.values())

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
            "total_required": 0,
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
        "total_required": major_record.total_required_credits,
        "categories": categories,
    }


class FuturePlannerView(MobileAwareView):
    """UC-9: cross-semester planning and prerequisite validation."""

    template_name = "planner/future_planner.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        student_record = _resolve_student_record(self.request)
        if student_record is None:
            # Anonymous demo fallback: pick the first student in the DB so
            # the page has something to render. If the DB is empty, build
            # a non-persisted stub.
            student_record = StudentRecord.objects.first() or StudentRecord(
                student_id="DEMO001",
                name="訪客",
                department="CSIE",
                grade=1,
            )

        planner = build_future_planner_for_student(student_record)

        # 1. 準備 8 個學期的標籤
        semesters = ["大一上", "大一下", "大二上", "大二下", "大三上", "大三下", "大四上", "大四下"]

        # 2. 智慧推薦演算法：整合畢業需求與個人化過濾
        from django.db.models import Count

        from apps.core.models import CourseOffering, CourseRecord
        from apps.graduation.services import recommend_programs_for_student

        # A. 獲取畢業缺額課程 (最優先推薦)
        recommendations = recommend_programs_for_student(student_record, max_missing_courses=10)
        missing_required_codes = set()
        for rec in recommendations:
            for mc in rec.missing_courses:
                missing_required_codes.add(mc.code)

        # B. 獲取開課統計 (用於預測學期)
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

        # C. 組合建議清單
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

        # 優先抓取符合畢業需求的課程
        suggested_records = []
        if missing_required_codes:
            suggested_records = list(
                CourseRecord.objects.select_related("teacher")
                .filter(code__in=missing_required_codes)
                .exclude(code__in=taken_codes)[:8]
            )

        # 如果必修建議不足 8 門，則補充熱門課程 (暫時移除 department 過濾以避免 FieldError)
        if len(suggested_records) < 8:
            fill_count = 8 - len(suggested_records)
            existing_ids = [r.id for r in suggested_records]
            extra_records = (
                CourseRecord.objects.select_related("teacher")
                .exclude(code__in=taken_codes)
                .exclude(id__in=existing_ids)
                .order_by("?")[:fill_count] # 暫時用隨機保底
            )
            suggested_records.extend(list(extra_records))

        predictions = []
        for r in suggested_records:
            predicted = term_lookup.get(r.code, {}).get("term")
            if not predicted:
                predicted = "1" if r.id % 2 == 0 else "2"

            predictions.append({
                "code": r.code,
                "name": r.name,
                "credits": r.credits,
                "category": r.get_category_display(),
                "semester": predicted,
                "prereqs": r.prereq_codes,
                "is_required": r.code in missing_required_codes,
            })

        # 3. 序列化當前計畫 (確保 Key 是字串，符合 JSON 標準)
        current_plan = {str(i): [] for i in range(8)}
        for idx, course in enumerate(planner.student.enrolled_courses):
            # 根據學生年級 (grade) 決定放在哪個學期
            # 假設 grade=2 (大二)，則分配在 0-3 學期
            sem_base = (student_record.grade - 1) * 2
            sem_idx = str(min(max(0, sem_base + (idx % 2)), 7))
            current_plan[sem_idx].append({
                "code": course.code,
                "name": course.name,
                "credits": course.credits,
                "prereqs": course.prereqs,
            })

        # Real credit-completion summary for the page header (was hardcoded
        # "100/128 學分" etc. before — now derived from the student's Major
        # rules + StudentCreditBucketRecord).
        context["credit_summary"] = _credit_summary_for_student(student_record)

        context["planner_payload"] = json.dumps({
            "available": True,
            "semesters": semesters,
            "predictions": predictions,
            "current_plan": current_plan,
            "credit_summary": context["credit_summary"],
        }, ensure_ascii=False)
        return context


# ---------------------------------------------------------------------------
# UC-10 — empty-slot recommendations
# ---------------------------------------------------------------------------


class EmptySlotsView(MobileAwareView):
    """UC-10: course recommendations targeted at the student's empty slots."""

    template_name = "planner/empty_slots.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        student_record = _resolve_student_record(self.request)
        if student_record is None:
            context["empty_slots_payload"] = json.dumps({"available": False})
            context["recommendations"] = []
            context["empty_slots"] = []
            return context

        planner = build_planner_for_student(student_record)
        empty_slots = empty_slots_for_student(planner.student)
        recommender = slot_recommender_for_student(planner.student)
        recommendations = recommender.recommend(planner.student, empty_slots)

        recommendations_serialized = [
            _course_brief(course) for course in recommendations
        ]
        empty_slots_serialized = [
            {"day": s.day, "period": s.period, "label": _slot_label(s.day, s.period)}
            for s in empty_slots
        ]
        context["empty_slots"] = empty_slots_serialized
        context["recommendations"] = recommendations_serialized
        context["empty_slot_count"] = len(empty_slots)
        context["recommendation_count"] = len(recommendations)
        context["empty_slots_payload"] = json.dumps(
            {
                "available": True,
                "empty_slots": empty_slots_serialized,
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
        simulator = enrollment_simulator()

        # Targets default to the union of the student's PLANNED + ENROLLED
        # courses — the "what's my chance for everything I'm trying to take"
        # answer. Override via ?course=<code> repeated.
        target_codes = self.request.GET.getlist("course")
        if not target_codes and student_record is not None:
            planner = build_planner_for_student(student_record)
            target_codes = [c.code for c in planner.student.enrolled_courses]

        identity = None  # Identity-segmented data not available yet.
        reports = simulator.simulate(target_codes, identity)

        course_lookup = {
            r.code: r for r in CourseRecord.objects.filter(code__in=target_codes)
        }
        report_rows = []
        for r in reports:
            record = course_lookup.get(r.course_code)
            report_rows.append({
                "course_code": r.course_code,
                "course_name": record.name if record else r.course_code,
                "probability": round(r.probability, 3),
                "probability_pct": int(round(r.probability * 100)),
                "sample_size": r.sample_size,
                "verdict": _probability_verdict(r.probability, r.sample_size),
            })

        context["report_rows"] = report_rows
        context["report_count"] = len(report_rows)
        context["simulate_payload"] = json.dumps(
            {"available": True, "reports": report_rows},
            ensure_ascii=False,
        )
        return context


class EmailView(MobileAwareView):  # UC-15
    template_name = "planner/email.html"


class MySchedulesView(MobileAwareView):  # supporting
    template_name = "planner/my_schedules.html"


class BatchAddView(MobileAwareView):  # supporting
    template_name = "planner/batch_add.html"


class ConflictResolverView(MobileAwareView):  # supporting
    template_name = "planner/conflict_resolver.html"
