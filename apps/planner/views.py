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


# ---------------------------------------------------------------------------
# UC-3 — multi-version planner
# ---------------------------------------------------------------------------


class PlannerView(MobileAwareView):
    """UC-3: candidate buckets + generate_combinations preview.

    The view is stateless: each request rebuilds a fresh TimetablePlanner,
    seeds candidate buckets from any ``?slot=<key>:<course_code>`` query
    parameters, and runs ``generate_combinations()`` to surface the candidate
    timetables. This is enough for the demo flow; live session-backed
    candidate state will arrive when the React front-end has its own JSON
    POST endpoints.
    """

    template_name = "planner/planner.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        student_record = _resolve_student_record(self.request)
        if student_record is None:
            context["planner_payload"] = json.dumps(
                {"available": False, "reason": "no-student-record"}
            )
            context["candidate_buckets"] = []
            context["versions"] = []
            context["version_count"] = 0
            return context

        planner = build_planner_for_student(student_record)

        # Optional bootstrap: query string can pre-populate candidate buckets
        # so the URL is shareable. Format: ?slot=<bucket>:<course_code> repeated.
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
                # Bucket cap reached → silently ignore the extra pick.
                planner.add_candidate(bucket, course)

        versions = planner.generate_combinations()

        candidate_buckets = [
            {
                "slot": slot,
                "courses": [_course_brief(c) for c in courses],
            }
            for slot, courses in sorted(planner._candidates.items())
        ]
        version_dicts = [
            {
                "version_id": v.version_id,
                "course_codes": list(v.course_codes),
            }
            for v in versions
        ]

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
                "buckets": candidate_buckets,
                "versions": version_dicts,
            },
            ensure_ascii=False,
        )
        return context


class CompareView(MobileAwareView):  # UC-4 (張呈義 — placeholder)
    template_name = "planner/compare.html"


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

        sample_versions = [
            TimetableVersion(version_id="v1-draft", course_codes=()),
            TimetableVersion(
                version_id=version_id or "v2-current",
                course_codes=tuple(
                    c.code for c in planner.student.enrolled_courses[:3]
                ),
            ),
        ]
        for v in sample_versions:
            planner.save_version(v)

        history = [
            {
                "step": idx + 1,
                "active_version_id": memento.active_version_id,
                "version_count": len(memento.versions),
            }
            for idx, memento in enumerate(planner._undo_stack)
        ]

        context["version_id"] = version_id
        context["history"] = history
        context["can_undo"] = bool(planner._undo_stack)
        context["can_redo"] = bool(planner._redo_stack)
        context["active_version_id"] = planner._active_version_id
        context["edit_payload"] = json.dumps(
            {
                "available": True,
                "version_id": version_id,
                "history": history,
                "active_version_id": planner._active_version_id,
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
