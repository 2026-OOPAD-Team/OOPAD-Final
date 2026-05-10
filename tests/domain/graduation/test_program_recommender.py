from domain.graduation.program_recommender import (
    ProgramCourseRequirement,
    ProgramRecommender,
    ProgramRequirement,
)


def _course(code: str, credits: int = 3) -> ProgramCourseRequirement:
    return ProgramCourseRequirement(
        code=code,
        name=f"{code} 課程",
        credits=credits,
        offering_semesters=("113-1",),
    )


def test_recommender_returns_programs_missing_one_to_three_courses() -> None:
    program = ProgramRequirement(
        code="AI",
        name="AI 學程",
        required_credits=12,
        required_courses=(
            _course("CSIE4010"),
            _course("CSIE4020"),
            _course("CSIE4070"),
            _course("MATH3010"),
        ),
    )

    recommendations = ProgramRecommender().recommend(
        programs=(program,),
        completed_course_codes=("CSIE4010", "CSIE4020"),
        planned_course_codes=("CSIE4070",),
    )

    assert len(recommendations) == 1
    recommendation = recommendations[0]
    assert recommendation.code == "AI"
    assert recommendation.earned_credits == 9
    assert recommendation.matched_course_count == 3
    assert recommendation.completion_percent == 75.0
    assert [course.code for course in recommendation.missing_courses] == ["MATH3010"]


def test_recommender_filters_out_completed_and_too_distant_programs() -> None:
    completed = ProgramRequirement(
        code="DONE",
        name="已完成學程",
        required_credits=6,
        required_courses=(_course("A"), _course("B")),
    )
    distant = ProgramRequirement(
        code="FAR",
        name="距離太遠學程",
        required_credits=18,
        required_courses=(
            _course("A"),
            _course("B"),
            _course("C"),
            _course("D"),
            _course("E"),
            _course("F"),
        ),
    )

    recommendations = ProgramRecommender().recommend(
        programs=(completed, distant),
        completed_course_codes=("A", "B"),
    )

    assert recommendations == ()


def test_recommender_sorts_by_missing_count_then_completion_then_name() -> None:
    two_missing = ProgramRequirement(
        code="TWO",
        name="二門學程",
        required_credits=12,
        required_courses=(_course("A"), _course("B"), _course("C"), _course("D")),
    )
    one_missing_b = ProgramRequirement(
        code="B",
        name="乙學程",
        required_credits=9,
        required_courses=(_course("A"), _course("B"), _course("C")),
    )
    one_missing_a = ProgramRequirement(
        code="A",
        name="甲學程",
        required_credits=9,
        required_courses=(_course("A"), _course("B"), _course("D")),
    )

    recommendations = ProgramRecommender().recommend(
        programs=(two_missing, one_missing_b, one_missing_a),
        completed_course_codes=("A", "B"),
    )

    assert [recommendation.name for recommendation in recommendations] == [
        "乙學程",
        "甲學程",
        "二門學程",
    ]


def test_recommender_deduplicates_courses_before_counting() -> None:
    program = ProgramRequirement(
        code="DUP",
        name="重複規則學程",
        required_credits=6,
        required_courses=(_course("A"), _course("A"), _course("B")),
    )

    recommendations = ProgramRecommender().recommend(
        programs=(program,),
        completed_course_codes=("A",),
    )

    assert len(recommendations) == 1
    assert recommendations[0].total_course_count == 2
    assert [course.code for course in recommendations[0].missing_courses] == ["B"]
