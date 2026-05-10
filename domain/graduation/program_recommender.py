from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ProgramCourseRequirement:
    code: str
    name: str
    credits: int
    offering_semesters: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProgramRequirement:
    code: str
    name: str
    required_credits: int
    required_courses: tuple[ProgramCourseRequirement, ...]
    is_joined: bool = False


@dataclass(frozen=True)
class MissingProgramCourse:
    code: str
    name: str
    credits: int
    offering_semesters: tuple[str, ...]


@dataclass(frozen=True)
class ProgramRecommendation:
    code: str
    name: str
    required_credits: int
    earned_credits: int
    total_course_count: int
    matched_course_count: int
    missing_courses: tuple[MissingProgramCourse, ...]
    completion_percent: float
    is_joined: bool


class ProgramRecommender:
    """Recommend programs that are close to completion."""

    def __init__(self, min_missing_courses: int = 1, max_missing_courses: int = 3):
        self.min_missing_courses = min_missing_courses
        self.max_missing_courses = max_missing_courses

    def recommend(
        self,
        programs: tuple[ProgramRequirement, ...],
        completed_course_codes: tuple[str, ...],
        planned_course_codes: tuple[str, ...] = (),
    ) -> tuple[ProgramRecommendation, ...]:
        available_course_codes = set(completed_course_codes) | set(planned_course_codes)
        recommendations = [
            recommendation
            for program in programs
            if (recommendation := self._recommend_program(
                program,
                available_course_codes,
            )) is not None
        ]

        return tuple(sorted(
            recommendations,
            key=lambda recommendation: (
                len(recommendation.missing_courses),
                -recommendation.completion_percent,
                recommendation.name,
            ),
        ))

    def _recommend_program(
        self,
        program: ProgramRequirement,
        available_course_codes: set[str],
    ) -> ProgramRecommendation | None:
        required_courses = _deduplicate_required_courses(program.required_courses)
        if not required_courses:
            return None

        matched_courses = [
            course
            for course in required_courses
            if course.code in available_course_codes
        ]
        missing_courses = tuple(
            MissingProgramCourse(
                code=course.code,
                name=course.name,
                credits=course.credits,
                offering_semesters=course.offering_semesters,
            )
            for course in required_courses
            if course.code not in available_course_codes
        )

        missing_count = len(missing_courses)
        if not self.min_missing_courses <= missing_count <= self.max_missing_courses:
            return None

        earned_credits = min(
            program.required_credits,
            sum(course.credits for course in matched_courses),
        )
        completion_percent = _completion_percent(
            matched_count=len(matched_courses),
            total_count=len(required_courses),
        )

        return ProgramRecommendation(
            code=program.code,
            name=program.name,
            required_credits=program.required_credits,
            earned_credits=earned_credits,
            total_course_count=len(required_courses),
            matched_course_count=len(matched_courses),
            missing_courses=missing_courses,
            completion_percent=completion_percent,
            is_joined=program.is_joined,
        )


def _deduplicate_required_courses(
    required_courses: tuple[ProgramCourseRequirement, ...],
) -> tuple[ProgramCourseRequirement, ...]:
    deduplicated = {}
    for course in required_courses:
        deduplicated.setdefault(course.code, course)
    return tuple(deduplicated.values())


def _completion_percent(matched_count: int, total_count: int) -> float:
    if total_count == 0:
        return 0.0
    return round(matched_count / total_count * 100, 1)
