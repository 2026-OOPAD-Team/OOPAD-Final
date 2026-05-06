from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RequiredCoursePlan:
    code: str
    name: str
    identity_name: str
    prereq_codes: tuple[str, ...] = ()


@dataclass(frozen=True)
class GraduationPlan:
    target_semester: str
    completed_course_codes: tuple[str, ...]
    planned_course_semesters: dict[str, str]
    required_courses: tuple[RequiredCoursePlan, ...]
    course_offering_semesters: dict[str, tuple[str, ...]]
    identity_credit_deficits: dict[str, int]


@dataclass(frozen=True)
class FeasibilityRisk:
    course_code: str
    course_name: str
    identity_name: str
    reason: str
    suggestion: str


@dataclass(frozen=True)
class FeasibilityReport:
    target_semester: str
    feasible: bool
    risks: tuple[FeasibilityRisk, ...]
    credit_deficits: dict[str, int]
    earliest_graduation_semester: str | None


class GraduationFeasibilityChecker:
    """Check if required courses can be completed by the target semester."""

    def check(self, plan: GraduationPlan) -> FeasibilityReport:
        completed = set(plan.completed_course_codes)
        planned_by_target = {
            course_code
            for course_code, semester in plan.planned_course_semesters.items()
            if _semester_lte(semester, plan.target_semester)
        }
        available_by_target = completed | planned_by_target

        risks = []
        credit_deficits = {
            identity_name: deficit
            for identity_name, deficit in plan.identity_credit_deficits.items()
            if deficit > 0
        }

        for course in plan.required_courses:
            if course.code in available_by_target:
                risks.extend(self._check_prereqs(course, plan, completed))
                continue

            planned_semester = plan.planned_course_semesters.get(course.code)
            if planned_semester and not _semester_lte(planned_semester, plan.target_semester):
                risks.append(FeasibilityRisk(
                    course_code=course.code,
                    course_name=course.name,
                    identity_name=course.identity_name,
                    reason=f"已排在目標畢業學期之後：{planned_semester}",
                    suggestion=f"將 {course.name} 提前到 {plan.target_semester} 前完成。",
                ))
                continue

            offering_semesters = plan.course_offering_semesters.get(course.code, ())
            if not _has_offering_by_target(offering_semesters, plan.target_semester):
                risks.append(FeasibilityRisk(
                    course_code=course.code,
                    course_name=course.name,
                    identity_name=course.identity_name,
                    reason="目標畢業前沒有可用開課紀錄。",
                    suggestion="延後目標畢業學期，或向系辦確認替代課程。",
                ))
                continue

            risks.append(FeasibilityRisk(
                course_code=course.code,
                course_name=course.name,
                identity_name=course.identity_name,
                reason="尚未排入目標畢業前的修課計畫。",
                suggestion=f"在 {plan.target_semester} 前排入 {course.name}。",
            ))

        feasible = len(risks) == 0 and len(credit_deficits) == 0
        return FeasibilityReport(
            target_semester=plan.target_semester,
            feasible=feasible,
            risks=tuple(risks),
            credit_deficits=credit_deficits,
            earliest_graduation_semester=(
                plan.target_semester if feasible else _next_semester(plan.target_semester)
            ),
        )

    def _check_prereqs(
        self,
        course: RequiredCoursePlan,
        plan: GraduationPlan,
        completed: set[str],
    ) -> list[FeasibilityRisk]:
        planned_semester = plan.planned_course_semesters.get(course.code)
        if planned_semester is None:
            return []

        risks = []
        for prereq_code in course.prereq_codes:
            if prereq_code in completed:
                continue

            prereq_semester = plan.planned_course_semesters.get(prereq_code)
            if prereq_semester and _semester_lt(prereq_semester, planned_semester):
                continue

            risks.append(FeasibilityRisk(
                course_code=course.code,
                course_name=course.name,
                identity_name=course.identity_name,
                reason=f"先修課 {prereq_code} 尚未於修課前完成。",
                suggestion=f"先在 {planned_semester} 前完成 {prereq_code}。",
            ))
        return risks


def _semester_key(semester: str) -> tuple[int, int]:
    year, term = semester.split("-", maxsplit=1)
    return int(year), int(term)


def _semester_lte(left: str, right: str) -> bool:
    return _semester_key(left) <= _semester_key(right)


def _semester_lt(left: str, right: str) -> bool:
    return _semester_key(left) < _semester_key(right)


def _has_offering_by_target(
    offering_semesters: tuple[str, ...],
    target_semester: str,
) -> bool:
    return any(_semester_lte(semester, target_semester) for semester in offering_semesters)


def _next_semester(semester: str) -> str:
    year, term = _semester_key(semester)
    if term == 1:
        return f"{year}-2"
    return f"{year + 1}-1"
