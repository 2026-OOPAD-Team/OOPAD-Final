from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils.http import urlencode

from apps.core import semester as current_semester
from apps.core.models import StudentRecord
from apps.core.views import MobileAwareView, resolve_authenticated_student
from apps.graduation.models import GraduationRequirementRecord, StudentIdentityRecord
from apps.graduation.services import (
    build_feasibility_timeline,
    build_graduation_plan,
    load_student_taken_credits,
    recommend_programs_for_student,
    requirement_record_to_identity,
)
from domain.graduation.feasibility import (
    GraduationFeasibilityChecker,
    semester_key,
)
from domain.graduation.program_recommender import ProgramRecommendation
from domain.graduation.tracker import SimpleGraduationTracker
from domain.planner.timetable_version import TimetableVersion

_IDENTITY_ORDER = {
    "major": 0,
    "double_major": 1,
    "minor": 2,
    "program": 3,
}

# Alias the project-wide semester tuple. Bump ``apps.core.semester``
# at term rollover; this module no longer carries its own constant.
CURRENT_SEMESTER: tuple[int, int] = current_semester.TUPLE

# Tab definitions for a "typical" 4-year track. Each entry is
# (grade_year, term, label_prefix) where label_prefix is the Chinese
# academic-class label (大三下 / 大四上 / 大四下 / 延畢一學期). Grade 5 means
# the term sits one year past the senior year, i.e. delayed graduation.
_FEASIBILITY_TAB_DEFS: tuple[tuple[int, int, str], ...] = (
    (3, 2, "大三下"),
    (4, 1, "大四上"),
    (4, 2, "大四下"),
    (5, 1, "延畢一學期"),
)


# 計算進度條 已修學分 / 需求學分 * 100
def _progress_percent(earned: int, required: int) -> float:
    if required == 0:
        return 100.0
    return min(100.0, earned / required * 100)

# 計算圓環偏移量
def _ring_offset(percent: float) -> str:
    circumference = 213.6
    return f"{circumference * (1 - percent / 100):.1f}"


def _build_identity_progress(student: StudentRecord) -> tuple[list[dict], list[dict]]:
    identity_records = (
        StudentIdentityRecord.objects
        .filter(student=student)
        .select_related("requirement")
        .prefetch_related("requirement__rules")
    )
    identity_records = sorted(
        identity_records,
        key=lambda record: (
            _IDENTITY_ORDER.get(record.requirement.identity_type, 99),
            record.requirement.code,
            record.requirement.name,
        ),
    )
    identities = tuple(
        requirement_record_to_identity(record.requirement)
        for record in identity_records
    )
    taken_credits = load_student_taken_credits(student)

    tracker = SimpleGraduationTracker(
        identities=identities,
        taken_credits=taken_credits,
    )
    report = tracker.evaluate(
        TimetableVersion(version_id="dashboard", course_codes=())
    )

    identity_progress = []
    deficit_items = []
    for record in identity_records:
        requirement = record.requirement
        rules = list(requirement.rules.all())
        is_program = requirement.identity_type == requirement.IdentityType.PROGRAM
        required_credits = sum(rule.min_credits for rule in rules)
        deficit = report.per_identity.get(requirement.name, 0)
        earned_credits = max(0, required_credits - deficit)
        percent = _progress_percent(earned_credits, required_credits)

        categories = []
        for rule in rules:
            earned = min(
                taken_credits.get(rule.code_prefix, 0),
                rule.min_credits,
            )
            rule_deficit = max(0, rule.min_credits - earned)
            category = {
                "name": rule.name,
                "earned_credits": earned,
                "required_credits": rule.min_credits,
                "deficit": rule_deficit,
                "percent": _progress_percent(earned, rule.min_credits),
                "code_prefix": rule.code_prefix,
                "fill_color": (
                    "var(--accent-500)" if is_program else "var(--primary-700)"
                ),
            }
            categories.append(category)
            if rule_deficit > 0:
                deficit_items.append({
                    "identity_name": requirement.name,
                    "name": rule.name,
                    "credits": rule_deficit,
                    "code_prefix": rule.code_prefix,
                })

        identity_progress.append({
            "name": requirement.name,
            "identity_type_label": requirement.get_identity_type_display(),
            "code": requirement.code,
            "academic_year": requirement.academic_year,
            "earned_credits": earned_credits,
            "required_credits": required_credits,
            "deficit": deficit,
            "satisfied": deficit == 0,
            "percent": percent,
            "ring_offset": _ring_offset(percent),
            "is_program": is_program,
            "categories": categories,
        })

    return identity_progress, deficit_items


class DashboardView(MobileAwareView):  # UC-6
    template_name = "graduation/dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        student = resolve_authenticated_student(self.request)
        if student is None:
            context["identity_progress"] = []
            context["deficit_items"] = []
            context["can_graduate"] = False
            context["program_rec_count"] = 0
            context["program_rec_top"] = None
            return context

        identity_progress, deficit_items = _build_identity_progress(student)

        context["identity_progress"] = identity_progress
        context["deficit_items"] = deficit_items
        context["can_graduate"] = all(item["satisfied"] for item in identity_progress)

        # 相似學程推薦 card: surface the real recommender output instead
        # of the previous hardcoded "6 個學程符合 60%" copy. The card only
        # needs a count and the single best (highest-completion) match;
        # the full list lives on the programs page it links to.
        recommendations = recommend_programs_for_student(student)
        best = max(
            recommendations,
            key=lambda rec: rec.completion_percent,
            default=None,
        )
        context["program_rec_count"] = len(recommendations)
        context["program_rec_top"] = (
            {"name": best.name, "completion_percent": best.completion_percent}
            if best is not None else None
        )

        return context


class FeasibilityView(MobileAwareView):  # UC-7
    template_name = "graduation/feasibility.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        student = resolve_authenticated_student(self.request)
        # Default target depends on the student's grade so we don't ship a
        # 2-3 year stale label like the old "113-1". Anonymous visitors
        # fall back to a senior-level default so the empty state still
        # renders sensible tabs.
        default_grade = student.grade if student is not None else 4
        target_semester = self.request.GET.get(
            "target",
            _default_target_semester(default_grade),
        )

        if student is None:
            context["target_semester"] = target_semester
            context["report"] = None
            context["risks"] = []
            context["credit_deficits"] = []
            context["identity_progress"] = []
            context["timeline_terms"] = []
            context["target_options"] = _build_target_options(
                target_semester, default_grade,
            )
            context["feasibility_summary"] = _empty_feasibility_summary(target_semester)
            return context

        plan = build_graduation_plan(student, target_semester=target_semester)
        report = GraduationFeasibilityChecker().check(plan)
        credit_deficits = [
            {"identity_name": identity_name, "deficit": deficit}
            for identity_name, deficit in report.credit_deficits.items()
        ]

        context["target_semester"] = target_semester
        context["report"] = report
        context["risks"] = report.risks
        context["credit_deficits"] = credit_deficits
        identity_progress = _build_identity_progress(student)[0]
        context["identity_progress"] = identity_progress
        timeline_terms = build_feasibility_timeline(student)
        _mark_risky_timeline_courses(timeline_terms, report.risks)

        context["timeline_terms"] = timeline_terms
        context["required_course_count"] = len(plan.required_courses)
        context["completed_course_count"] = len(plan.completed_course_codes)
        context["planned_course_count"] = len(plan.planned_course_semesters)
        context["has_course_requirements"] = len(plan.required_courses) > 0
        context["has_any_blocker"] = bool(credit_deficits or report.risks)
        context["target_options"] = _build_target_options(
            target_semester, student.grade,
        )
        context["feasibility_summary"] = _build_feasibility_summary(
            target_semester=target_semester,
            report=report,
            risks=report.risks,
            credit_deficits=credit_deficits,
            identity_progress=identity_progress,
            grade=student.grade,
        )

        return context


class ProgramsView(MobileAwareView):  # UC-8
    template_name = "graduation/programs.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        student = resolve_authenticated_student(self.request)
        # Success banner target after a join POST (see ``post`` below).
        context["joined_name"] = self.request.GET.get("joined", "")

        if student is None:
            context["student_summary"] = None
            context["program_recommendations"] = []
            context["recommendation_count"] = 0
            return context

        identity_progress, _ = _build_identity_progress(student)
        recommendations = recommend_programs_for_student(student)

        context["student_summary"] = _build_student_summary(student, identity_progress)
        context["program_recommendations"] = [
            _program_recommendation_context(recommendation, index)
            for index, recommendation in enumerate(recommendations)
        ]
        context["recommendation_count"] = len(recommendations)
        return context

    def post(self, request, *args, **kwargs):
        """加入規劃 — join the student to a program's graduation rules.

        Creates the ``StudentIdentityRecord`` linking the student to the
        program's ``GraduationRequirementRecord``. ``get_or_create``
        keeps a double-submit idempotent. On success we bounce back with
        ``?joined=<name>`` so the page can show a confirmation banner.
        """
        login_redirect = HttpResponseRedirect(
            f"{reverse('core:login')}?next={reverse('graduation:programs')}"
        )
        if not request.user.is_authenticated:
            return login_redirect
        student = resolve_authenticated_student(request)
        if student is None:
            return login_redirect

        program_code = (request.POST.get("program_code") or "").strip()
        requirement = get_object_or_404(
            GraduationRequirementRecord,
            identity_type=GraduationRequirementRecord.IdentityType.PROGRAM,
            code=program_code,
        )
        StudentIdentityRecord.objects.get_or_create(
            student=student,
            requirement=requirement,
        )
        params = urlencode({"joined": requirement.name})
        return HttpResponseRedirect(f"{reverse('graduation:programs')}?{params}")


class CreditTransferView(MobileAwareView):  # supporting
    """Credit transfer workflow.

    No CreditTransferRecord model exists yet; the previous template
    showed fake "5 門已輸入, 12 學分通過" numbers. Replace with an
    honest empty-state explaining what the workflow would do once a
    model + admin form lands. Keeps the route reachable so the nav
    link doesn't 404.
    """
    template_name = "graduation/credit_transfer.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["records_count"] = 0
        return context


def _mark_risky_timeline_courses(timeline_terms: list[dict], risks) -> None:
    risk_course_codes = {risk.course_code for risk in risks}
    for term in timeline_terms:
        has_risky_course = False
        for course in term["courses"]:
            if course["code"] in risk_course_codes and course["state"] != "done":
                course["state"] = "risk"
                has_risky_course = True
        if has_risky_course:
            term["state"] = "risk"


def _format_semester(year: int, term: int) -> str:
    return f"{year}-{term}"


def _compute_feasibility_tabs(
    grade: int,
    current_semester: tuple[int, int] = CURRENT_SEMESTER,
) -> list[dict]:
    """Derive target-semester tabs from student grade + current term.

    Given the student is currently in grade ``G`` during academic year
    ``Y`` term ``T``, term ``(g, t)`` of a 4-year track corresponds to
    semester ``(Y - G + g, t)``. We surface 大三下 through 延畢一學期 by
    default, so a 大二下 student in 114-2 sees 115-2 / 116-1 / 116-2 / 117-1.
    A 大四下 student in 114-2 sees 113-2 / 114-1 / 114-2 / 115-1, with the
    earlier two already in the past relative to ``current_semester``.
    """
    current_year, current_term = current_semester
    safe_grade = max(1, grade)
    tabs: list[dict] = []
    for tab_grade, term, label_prefix in _FEASIBILITY_TAB_DEFS:
        year = current_year - safe_grade + tab_grade
        semester = _format_semester(year, term)
        is_past = (year, term) < (current_year, current_term)
        is_current = (year, term) == (current_year, current_term)
        tabs.append({
            "semester": semester,
            "label": f"{label_prefix} ({semester})",
            "label_short": label_prefix,
            "is_past": is_past,
            "is_current": is_current,
        })
    return tabs


def _default_target_semester(grade: int) -> str:
    """Pick the first non-past tab as the default target.

    For a sophomore in 114-2 this returns 115-2 (大三下). For a senior
    already in 114-2 the first non-past tab is 大四下 = 114-2 itself.
    """
    tabs = _compute_feasibility_tabs(grade)
    for tab in tabs:
        if not tab["is_past"]:
            return tab["semester"]
    return tabs[-1]["semester"]


def _build_target_options(
    target_semester: str,
    grade: int = 4,
) -> list[dict]:
    return [
        {
            "semester": tab["semester"],
            "label": tab["label"],
            "active": tab["semester"] == target_semester,
            "is_past": tab["is_past"],
            "is_current": tab["is_current"],
        }
        for tab in _compute_feasibility_tabs(grade)
    ]


def _empty_feasibility_summary(target_semester: str) -> dict:
    return {
        "target_semester": target_semester,
        "feasible": False,
        "status_title": "尚無學生資料",
        "status_detail": "建立學生、畢業規則與修課紀錄後即可檢查畢業可行性。",
        "blocker_count": 0,
        "total_earned_credits": 0,
        "total_required_credits": 0,
        "total_deficit_credits": 0,
        "completion_percent": 0.0,
        "mobile_ring_offset": "251.3",
        "suggested_semester": target_semester,
    }


def _snap_to_offered_target(raw_semester: str | None, grade: int) -> str | None:
    """Round a raw graduation semester UP to the nearest selectable tab.

    ``report.earliest_graduation_semester`` can be a summer term-3 (e.g.
    115-3) produced by the domain's 1→2→3 term cycle, but the target tabs
    only offer terms 1 and 2 (大三下 / 大四上 / 大四下 / 延畢一學期). Showing a
    "改選 115-3" link that has no matching tab reads as a numeric error and
    selects nothing. Snap up to the first offered tab >= the raw semester
    so the suggestion is always actionable.
    """
    if not raw_semester:
        return None
    tabs = _compute_feasibility_tabs(grade)
    raw_k = semester_key(raw_semester)
    for tab in tabs:
        if semester_key(tab["semester"]) >= raw_k:
            return tab["semester"]
    return tabs[-1]["semester"] if tabs else raw_semester


def _semesters_until(
    target_semester: str,
    current: tuple[int, int] = CURRENT_SEMESTER,
) -> int:
    """Regular semesters from the current term to ``target_semester``."""
    ty, tt = semester_key(target_semester)
    cy, ct = current
    return max(0, (ty - cy) * 2 + (tt - ct))


def _build_feasibility_summary(
    *,
    target_semester: str,
    report,
    risks,
    credit_deficits: list[dict],
    identity_progress: list[dict],
    grade: int = 4,
) -> dict:
    total_earned = sum(item["earned_credits"] for item in identity_progress)
    total_required = sum(item["required_credits"] for item in identity_progress)
    total_deficit = sum(item["deficit"] for item in identity_progress)
    blocker_count = len(risks) + len(credit_deficits)
    completion_percent = _progress_percent(total_earned, total_required)
    semesters_to_target = _semesters_until(target_semester)

    if report.feasible:
        status_title = f"{target_semester} 畢業可行"
        status_detail = (
            f"距今約 {semesters_to_target} 個學期。"
            "必修、計畫課程、先修順序與各身份別學分目前皆符合目標。"
        )
    else:
        status_title = f"{target_semester} 畢業不可行"
        status_detail = (
            f"距今約 {semesters_to_target} 個學期；偵測到 {len(risks)} 個課程風險與 "
            f"{len(credit_deficits)} 個身份別學分缺額。"
        )

    return {
        "target_semester": target_semester,
        "feasible": report.feasible,
        "status_title": status_title,
        "status_detail": status_detail,
        "blocker_count": blocker_count,
        "total_earned_credits": total_earned,
        "total_required_credits": total_required,
        "total_deficit_credits": total_deficit,
        "completion_percent": round(completion_percent, 1),
        "mobile_ring_offset": _mobile_ring_offset(completion_percent),
        "suggested_semester": (
            _snap_to_offered_target(report.earliest_graduation_semester, grade)
            or target_semester
        ),
        "semesters_to_target": semesters_to_target,
    }


def _mobile_ring_offset(percent: float) -> str:
    circumference = 251.3
    return f"{circumference * (1 - percent / 100):.1f}"


def _build_student_summary(student: StudentRecord, identity_progress: list[dict]) -> dict:
    earned_credits = sum(item["earned_credits"] for item in identity_progress)
    required_credits = sum(item["required_credits"] for item in identity_progress)
    joined_programs = [
        item["name"]
        for item in identity_progress
        if item["is_program"]
    ]

    return {
        "department": student.department,
        "grade": student.grade,
        "earned_credits": earned_credits,
        "required_credits": required_credits,
        "joined_programs": joined_programs,
        "joined_program_label": (
            "、".join(joined_programs) if joined_programs else "尚未加入學程"
        ),
    }


def _program_recommendation_context(
    recommendation: ProgramRecommendation,
    index: int,
) -> dict:
    missing_credits = sum(course.credits for course in recommendation.missing_courses)
    return {
        "code": recommendation.code,
        "name": recommendation.name,
        "required_credits": recommendation.required_credits,
        "earned_credits": recommendation.earned_credits,
        "missing_credits": max(
            0,
            recommendation.required_credits - recommendation.earned_credits,
        ),
        "missing_course_credits": missing_credits,
        "missing_course_count": len(recommendation.missing_courses),
        "matched_course_count": recommendation.matched_course_count,
        "total_course_count": recommendation.total_course_count,
        "completion_percent": recommendation.completion_percent,
        "is_joined": recommendation.is_joined,
        "is_top": index == 0,
        "ring_dash": _ring_dash(recommendation.completion_percent),
        "ring_color": _program_ring_color(recommendation.completion_percent),
        "missing_courses": [
            {
                "code": course.code,
                "name": course.name,
                "credits": course.credits,
                "offering_label": _offering_label(course.offering_semesters),
            }
            for course in recommendation.missing_courses
        ],
    }


def _ring_dash(percent: float) -> str:
    circumference = 226.2
    filled = circumference * percent / 100
    return f"{filled:.1f} {circumference:.1f}"


def _program_ring_color(percent: float) -> str:
    if percent >= 80:
        return "var(--success-500)"
    if percent >= 60:
        return "var(--accent-500)"
    return "var(--primary-500)"


def _offering_label(offering_semesters: tuple[str, ...]) -> str:
    if not offering_semesters:
        return "尚無開課紀錄"
    return "、".join(offering_semesters[-2:])
