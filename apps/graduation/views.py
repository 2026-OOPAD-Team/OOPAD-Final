from apps.core.models import StudentRecord
from apps.core.views import MobileAwareView
from apps.graduation.models import StudentIdentityRecord
from apps.graduation.services import (
    load_student_taken_credits,
    requirement_record_to_identity,
)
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

        context["identity_progress"] = identity_progress
        context["deficit_items"] = deficit_items
        context["can_graduate"] = report.can_graduate

        return context


class FeasibilityView(MobileAwareView):  # UC-7
    template_name = "graduation/feasibility.html"


class ProgramsView(MobileAwareView):  # UC-8
    template_name = "graduation/programs.html"


class CreditTransferView(MobileAwareView):  # supporting
    template_name = "graduation/credit_transfer.html"
