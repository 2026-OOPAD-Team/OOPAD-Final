from apps.core.models import StudentRecord
from apps.core.views import MobileAwareView
from apps.graduation.models import StudentIdentityRecord
from apps.graduation.services import (
    build_feasibility_timeline,
    build_graduation_plan,
    load_student_taken_credits,
    requirement_record_to_identity,
)
from domain.graduation.feasibility import GraduationFeasibilityChecker
from domain.graduation.tracker import SimpleGraduationTracker
from domain.planner.timetable_version import TimetableVersion

_IDENTITY_ORDER = {
    "major": 0,
    "double_major": 1,
    "minor": 2,
    "program": 3,
}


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

        student = StudentRecord.objects.first()
        if student is None:
            context["identity_progress"] = []
            context["deficit_items"] = []
            context["can_graduate"] = False
            return context

        identity_progress, deficit_items = _build_identity_progress(student)

        context["identity_progress"] = identity_progress
        context["deficit_items"] = deficit_items
        context["can_graduate"] = all(item["satisfied"] for item in identity_progress)

        return context


class FeasibilityView(MobileAwareView):  # UC-7
    template_name = "graduation/feasibility.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        target_semester = self.request.GET.get("target", "113-1")
        student = StudentRecord.objects.first()

        if student is None:
            context["target_semester"] = target_semester
            context["report"] = None
            context["risks"] = []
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
        context["identity_progress"] = _build_identity_progress(student)[0]
        timeline_terms = build_feasibility_timeline(student)
        _mark_risky_timeline_courses(timeline_terms, report.risks)

        context["timeline_terms"] = timeline_terms
        context["required_course_count"] = len(plan.required_courses)
        context["completed_course_count"] = len(plan.completed_course_codes)
        context["planned_course_count"] = len(plan.planned_course_semesters)
        context["has_course_requirements"] = len(plan.required_courses) > 0
        context["has_any_blocker"] = bool(credit_deficits or report.risks)

        return context


class ProgramsView(MobileAwareView):  # UC-8
    template_name = "graduation/programs.html"


class CreditTransferView(MobileAwareView):  # supporting
    template_name = "graduation/credit_transfer.html"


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
