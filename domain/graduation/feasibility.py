"""GraduationFeasibilityChecker — UC-7 目標畢業學期可行性檢查.

Pure-domain feasibility logic. Given a ``GraduationPlan`` (target semester +
completed courses + planned semesters + required courses + offering history +
identity credit deficits), produces a ``FeasibilityReport`` listing each risk
that prevents graduation by the target semester:

  - course not yet planned and not completed
  - course planned for a later semester than target
  - no offering recorded before target
  - prerequisite ordering violated

Owner: 蔡政翰 (Group C)

Notes
-----
- Pure functions; no Django, no I/O. ORM-side aggregation lives in
  ``apps.graduation.services.build_graduation_plan``.
- Semester format is ``"<year>-<term>"`` with term ∈ {1, 2, 3}, where 1 is
  上學期 (Fall), 2 is 下學期 (Spring), 3 is 暑修 (Summer). Ordering is
  lexicographic on (year, term), so the natural cycle reads
  1 → 2 → 3 → next-year-1.
"""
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
    # F10 total-credit gate. ``total_required_credits`` is the graduation
    # minimum (含自由選修) carried on GraduationRequirementRecord;
    # ``total_completed_credits`` is every completed credit the student has
    # earned, counted once. Both default to 0 so older callers (and the
    # pure-domain unit tests) that only exercise the three rule buckets keep
    # working unchanged.
    total_required_credits: int = 0
    total_completed_credits: int = 0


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
    # Free-elective / 總學分 shortfall left AFTER the three rule buckets are
    # filled. Kept separate from ``credit_deficits`` (which is per-identity
    # bucket deficits) so the UI can label it 自由選修/總學分 without
    # double-counting the bucket gaps. Defaults to 0.
    total_credit_deficit: int = 0


class GraduationFeasibilityChecker:
    """Determine whether ``plan.required_courses`` can all be cleared by the
    target semester, surfacing any blocker as a ``FeasibilityRisk``.

    The check is pure — input is a fully-formed ``GraduationPlan`` (assembled
    by ``apps.graduation.services.build_graduation_plan``); no DB access here.
    """

    def check(self, plan: GraduationPlan) -> FeasibilityReport:
        """Evaluate ``plan`` and return the per-risk report.

        Args:
            plan: Pre-assembled graduation plan.

        Returns:
            ``FeasibilityReport`` with ``feasible=True`` iff every required
            course can be cleared by the target semester AND every identity's
            credit deficit is zero.
        """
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

        # F10 總學分 gate. The graduation minimum (含自由選修) is only met
        # when the student's total completed credits reach
        # ``total_required_credits``. Subtracting the bucket deficits avoids
        # double-counting: those missing bucket credits ALSO count toward the
        # total, so the free-elective shortfall left after the buckets are
        # filled is ``required − completed − Σ bucket_deficits``. A student
        # with every bucket satisfied but the total still short surfaces here.
        bucket_deficit_total = sum(plan.identity_credit_deficits.values())
        total_credit_deficit = max(
            0,
            plan.total_required_credits
            - plan.total_completed_credits
            - bucket_deficit_total,
        )

        feasible = (
            len(risks) == 0
            and len(credit_deficits) == 0
            and total_credit_deficit == 0
        )
        return FeasibilityReport(
            target_semester=plan.target_semester,
            feasible=feasible,
            risks=tuple(risks),
            credit_deficits=credit_deficits,
            earliest_graduation_semester=(
                plan.target_semester if feasible else _next_semester(plan.target_semester)
            ),
            total_credit_deficit=total_credit_deficit,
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


def semester_key(semester: str) -> tuple[int, int]:
    year, term = semester.split("-", maxsplit=1)
    return int(year), int(term)


def _semester_lte(left: str, right: str) -> bool:
    return semester_key(left) <= semester_key(right)


def _semester_lt(left: str, right: str) -> bool:
    return semester_key(left) < semester_key(right)


def _has_offering_by_target(
    offering_semesters: tuple[str, ...],
    target_semester: str,
) -> bool:
    return any(_semester_lte(semester, target_semester) for semester in offering_semesters)


def _next_semester(semester: str) -> str:
    """Return the next semester in the 1 → 2 → 3 → next-year-1 cycle.

    Args:
        semester: ``"<year>-<term>"`` with term ∈ {1, 2, 3}.

    Raises:
        ValueError: if term is outside {1, 2, 3}.
    """
    year, term = semester_key(semester)
    if term == 1:
        return f"{year}-2"
    if term == 2:
        return f"{year}-3"
    if term == 3:
        return f"{year + 1}-1"
    raise ValueError(f"unknown term {term} in semester {semester!r}")
