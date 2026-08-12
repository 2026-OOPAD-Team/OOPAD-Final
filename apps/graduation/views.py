from django.http import HttpRequest, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils.http import urlencode

from apps.core.models import StudentRecord
from apps.core.views import MobileAwareView, resolve_authenticated_student
from apps.graduation.models import GraduationRequirementRecord, StudentIdentityRecord
from apps.graduation.services import (
    build_feasibility_timeline,
    build_graduation_plan,
    compute_feasibility_tabs,
    default_target_semester,
    has_degree_identity,
    load_student_taken_credits,
    load_student_total_completed_credits,
    recommend_programs_for_student,
    requirement_record_to_identity,
    semesters_until,
    student_credit_totals,
    sync_credit_buckets_from_completions,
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

# The target-semester math moved to ``apps.graduation.services`` so the
# planner's UC-4 compare can reuse it. Thin aliases keep this module's
# historical private names valid for existing call sites and tests.
_compute_feasibility_tabs = compute_feasibility_tabs
_default_target_semester = default_target_semester
_semesters_until = semesters_until


def _is_student_request(request, student: StudentRecord | None) -> bool:
    """Whether this request is a signed-in student (P15 state 2 vs 3).

    ``getattr`` on ``user`` mirrors ``resolve_authenticated_student``: a bare
    ``RequestFactory`` request carries no ``user`` and must read as "not a
    student" rather than raising.
    """
    user = getattr(request, "user", None)
    return bool(user is not None and user.is_authenticated and student is not None)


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
    total_completed_credits = load_student_total_completed_credits(student)

    tracker = SimpleGraduationTracker(
        identities=identities,
        taken_credits=taken_credits,
    )
    report = tracker.evaluate(
        TimetableVersion(version_id="dashboard", course_codes=())
    )

    # Sum of every identity's bucket deficit. The F10 total-credit gate must
    # subtract the SAME aggregate the domain feasibility checker uses
    # (``sum(plan.identity_credit_deficits.values())``); subtracting only the
    # current identity's own bucket gap would let a multi-identity student
    # double-count another identity's shortfall into this identity's 自由選修
    # figure, diverging from the feasibility page.
    all_bucket_deficit = sum(report.per_identity.values())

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
        # F10 總學分 gate. The graduation minimum (含自由選修) usually exceeds
        # the three rule buckets; the free-elective shortfall left after the
        # buckets are filled is required − completed − Σ bucket_deficits (the
        # subtraction avoids double-counting the bucket gap). It subtracts the
        # aggregate bucket deficit across all identities, matching the domain
        # feasibility checker, so the dashboard and feasibility page agree. An
        # identity is only satisfied when BOTH its buckets and this total are met.
        total_credit_deficit = max(
            0,
            requirement.total_required_credits
            - total_completed_credits
            - all_bucket_deficit,
        )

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

        if total_credit_deficit > 0:
            deficit_items.append({
                "identity_name": requirement.name,
                "name": "自由選修 / 總學分",
                "credits": total_credit_deficit,
                "code_prefix": "FREE",
            })

        identity_progress.append({
            "name": requirement.name,
            "identity_type_label": requirement.get_identity_type_display(),
            "code": requirement.code,
            "academic_year": requirement.academic_year,
            "earned_credits": earned_credits,
            "required_credits": required_credits,
            "deficit": deficit,
            "satisfied": deficit == 0 and total_credit_deficit == 0,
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
        # Success banner targets after an identity join / leave POST.
        context["joined_name"] = self.request.GET.get("joined", "")
        context["left_name"] = self.request.GET.get("left", "")

        student = resolve_authenticated_student(self.request)
        # P15: the template needs the three identity states apart — anonymous
        # visitor, signed-in non-student account, and student with no identity
        # joined yet. ``is_student`` is the second axis; the third falls out of
        # an empty ``identity_progress``.
        context["is_student"] = _is_student_request(self.request, student)
        if student is None:
            context["identity_progress"] = []
            context["deficit_items"] = []
            context["can_graduate"] = False
            context["program_rec_count"] = 0
            context["program_rec_top"] = None
            context["available_identity_requirements"] = []
            context["total_completed_credits"] = 0
            context["total_required_credits"] = 0
            context["has_degree_identity"] = False
            return context

        identity_progress, deficit_items = _build_identity_progress(student)
        context["has_degree_identity"] = has_degree_identity(student)

        # F31 canonical 已修/應修總學分 — the same pair the course home, UC-9
        # planner and UC-7 feasibility show, so the numbers agree across pages.
        (
            context["total_completed_credits"],
            context["total_required_credits"],
        ) = student_credit_totals(student)

        context["identity_progress"] = identity_progress
        context["deficit_items"] = deficit_items
        context["can_graduate"] = all(item["satisfied"] for item in identity_progress)

        # UC-6 main-flow step 1: 設定身分別. Programs join on the programs
        # page; the other three identity types join here. Only offer rules
        # the student hasn't attached yet.
        context["available_identity_requirements"] = list(
            GraduationRequirementRecord.objects
            .exclude(identity_type=GraduationRequirementRecord.IdentityType.PROGRAM)
            .exclude(student_identities__student=student)
            .order_by("identity_type", "code")
        )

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
        # P15: same three-state split the dashboard uses.
        context["is_student"] = _is_student_request(self.request, student)

        if student is None:
            context["target_semester"] = target_semester
            context["report"] = None
            context["risks"] = []
            context["credit_deficits"] = []
            context["identity_progress"] = []
            context["timeline_terms"] = []
            # The mobile template always renders the 套用此路徑到課表 button;
            # give the anonymous branch a bare planner target so the link is
            # never empty (there are no risk courses to deep-link here).
            context["apply_plan_url"] = reverse("planner:planner")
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
        # F10: the 總學分 (含自由選修) shortfall left after the three buckets
        # are filled is a distinct blocker. Surfaced as its own row so the
        # student sees "還缺 N 學分自由選修/總學分" instead of a silent pass.
        if report.total_credit_deficit > 0:
            credit_deficits.append({
                "identity_name": "總學分（含自由選修）",
                "deficit": report.total_credit_deficit,
            })

        context["target_semester"] = target_semester
        context["report"] = report
        context["risks"] = report.risks
        context["credit_deficits"] = credit_deficits
        # 套用建議排課: deep-link the risk courses into the planner via its
        # ``?slot=<bucket>:<code>`` bootstrap. One bucket per course so every
        # generated combination includes every must-schedule course (planner
        # buckets are pick-one-per-bucket). Cap at 6 to keep the URL sane.
        risk_codes: list[str] = []
        for risk in report.risks:
            if risk.course_code not in risk_codes:
                risk_codes.append(risk.course_code)
        apply_plan_url = reverse("planner:planner")
        if risk_codes:
            params = urlencode(
                [("slot", f"建議{i}:{code}") for i, code in enumerate(risk_codes[:6], start=1)],
            )
            apply_plan_url = f"{apply_plan_url}?{params}"
        context["apply_plan_url"] = apply_plan_url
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
            total_completed_credits=plan.total_completed_credits,
            total_required_credits=plan.total_required_credits,
            has_degree_identity=has_degree_identity(student),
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
        # F11: joining an identity can introduce new bucket prefixes; already
        # completed courses that route into them must accrue immediately, so
        # the dashboard rings are correct without a detour through 修課紀錄.
        # Recompute is idempotent (rebuilds every bucket from scratch).
        sync_credit_buckets_from_completions(student)
        params = urlencode({"joined": requirement.name})
        return HttpResponseRedirect(f"{reverse('graduation:programs')}?{params}")


class IdentityJoinView(MobileAwareView):  # UC-6 main-flow step 1
    """設定身分別 — attach a major/double-major/minor rule to the student.

    Mirrors ``ProgramsView.post``: ``get_or_create`` keeps a double-submit
    idempotent, and program rules are excluded so the programs page stays
    the single join path for 學程. Redirects back to the dashboard with
    ``?joined=<name>`` for the confirmation banner.
    """

    def get(
        self,
        request: HttpRequest,
        *args: object,
        **kwargs: object,
    ) -> HttpResponseRedirect:
        # This is a POST-only action URL with no template of its own. A GET
        # lands here when a user opens the URL directly (bookmark, typed
        # address, link prefetch), so redirect to the dashboard instead of
        # falling through to TemplateView.get and crashing with a 500.
        return HttpResponseRedirect(reverse("graduation:dashboard"))

    def post(self, request, *args, **kwargs):
        login_redirect = HttpResponseRedirect(
            f"{reverse('core:login')}?next={reverse('graduation:dashboard')}"
        )
        if not request.user.is_authenticated:
            return login_redirect
        student = resolve_authenticated_student(request)
        if student is None:
            return login_redirect

        requirement_code = (request.POST.get("requirement_code") or "").strip()
        requirement = get_object_or_404(
            GraduationRequirementRecord.objects.exclude(
                identity_type=GraduationRequirementRecord.IdentityType.PROGRAM,
            ),
            code=requirement_code,
        )
        StudentIdentityRecord.objects.get_or_create(
            student=student,
            requirement=requirement,
        )
        # F11: recompute buckets so a newly joined major/雙主修/輔系 counts
        # the student's already-completed courses immediately. Idempotent.
        sync_credit_buckets_from_completions(student)
        params = urlencode({"joined": requirement.name})
        return HttpResponseRedirect(f"{reverse('graduation:dashboard')}?{params}")


class IdentityLeaveView(MobileAwareView):  # UC-6 — remove a joined identity
    """移除身分別 — detach a joined requirement from the student.

    Mirror of :class:`IdentityJoinView`: POST-only action URL,
    login-gated, idempotent (removing an identity that was never joined
    is a no-op). Programs joined on the 學程推薦 page are removable here
    too — the dashboard ring cards are the one place every joined
    identity is visible. Progress / recommendations derive from
    ``StudentIdentityRecord`` at request time, so deleting the row is
    the whole cleanup; completed enrollments are untouched.
    """

    def get(
        self,
        request: HttpRequest,
        *args: object,
        **kwargs: object,
    ) -> HttpResponseRedirect:
        # POST-only action URL — a direct GET redirects to the dashboard
        # instead of crashing through TemplateView.get (same guard as
        # IdentityJoinView).
        return HttpResponseRedirect(reverse("graduation:dashboard"))

    def post(self, request, *args, **kwargs):
        login_redirect = HttpResponseRedirect(
            f"{reverse('core:login')}?next={reverse('graduation:dashboard')}"
        )
        if not request.user.is_authenticated:
            return login_redirect
        student = resolve_authenticated_student(request)
        if student is None:
            return login_redirect

        requirement_code = (request.POST.get("requirement_code") or "").strip()
        requirement = get_object_or_404(
            GraduationRequirementRecord, code=requirement_code,
        )
        StudentIdentityRecord.objects.filter(
            student=student, requirement=requirement,
        ).delete()
        # F11: recompute buckets after leaving so credits that were routed
        # into the departed identity's buckets by link overrides flow back to
        # the remaining identities (and its buckets drop out entirely).
        # Idempotent — leaving an identity never joined recomputes the same
        # snapshot.
        sync_credit_buckets_from_completions(student)
        params = urlencode({"left": requirement.name})
        return HttpResponseRedirect(f"{reverse('graduation:dashboard')}?{params}")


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
        "threshold_missing": True,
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


def _build_feasibility_summary(
    *,
    target_semester: str,
    report,
    risks,
    credit_deficits: list[dict],
    identity_progress: list[dict],
    grade: int = 4,
    total_completed_credits: int | None = None,
    total_required_credits: int | None = None,
    has_degree_identity: bool = False,
) -> dict:
    # F10: prefer the real 總學分 numbers (all completed credits vs the
    # graduation minimum 含自由選修) over the sum of the three rule buckets,
    # which understates both. Falls back to the bucket sums only when the
    # caller can't supply them (legacy call sites) — a supplied threshold of 0
    # is a real answer (P22: no 主修/雙主修 means no graduation bar), not a
    # missing argument, so it must not slip into the fallback.
    if total_completed_credits is not None:
        total_earned = total_completed_credits
        total_required = total_required_credits or 0
    else:
        total_earned = sum(item["earned_credits"] for item in identity_progress)
        total_required = sum(item["required_credits"] for item in identity_progress)
    # P22: with no threshold there is nothing to measure the student against.
    # ``_progress_percent`` answers 100% for a 0 denominator, which drew a full
    # ring, and the F10 gate passes vacuously, which used to read 畢業可行.
    threshold_missing = total_required == 0
    total_deficit = max(0, total_required - total_earned)
    blocker_count = len(risks) + len(credit_deficits)
    completion_percent = (
        0.0 if threshold_missing else _progress_percent(total_earned, total_required)
    )
    semesters_to_target = _semesters_until(target_semester)

    if threshold_missing:
        status_title = f"{target_semester} 畢業可行性尚無法判定"
        status_detail = (
            "主修或雙主修的畢業規則未登錄總學分門檻，無法檢查總學分是否達標。"
            if has_degree_identity
            else (
                "尚未設定主修或雙主修，沒有畢業總學分門檻可檢查；"
                "學程與輔系不決定畢業門檻。請先至畢業規劃頁設定身分別。"
            )
        )
    elif report.feasible:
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
        "feasible": report.feasible and not threshold_missing,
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
        "threshold_missing": threshold_missing,
    }


def _mobile_ring_offset(percent: float) -> str:
    circumference = 251.3
    return f"{circumference * (1 - percent / 100):.1f}"


def _build_student_summary(student: StudentRecord, identity_progress: list[dict]) -> dict:
    # F31 canonical pair, the same one the dashboard / home / planner /
    # feasibility read. Summing ``identity_progress`` here (P21) put a
    # different number on this page than on the dashboard: 已修 double counted
    # every course F32 per-identity attribution files into two buckets, and
    # 應修 was Σ of each identity's rule minimums instead of the graduation
    # threshold — wrong even for a single-major student.
    earned_credits, required_credits = student_credit_totals(student)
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
