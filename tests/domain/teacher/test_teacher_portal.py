import pytest

from domain.teacher.teacher_portal import TeacherPortal


class DummyCourse:
    def __init__(self, code: str, name: str) -> None:
        self.code = code
        self.name = name

class DummyTeacher:
    def __init__(self, courses=None) -> None:
        self.courses = courses or []

class DummyReview:
    def __init__(
        self,
        teaching_quality: int,
        content_depth: int,
        workload: int,
        grading_sweetness: int,
    ) -> None:
        self.teaching_quality = teaching_quality
        self.content_depth = content_depth
        self.workload = workload
        self.grading_sweetness = grading_sweetness

class DummyReviewWithComment:
    def __init__(
        self,
        comment: str,
        is_anonymous: bool = True,
    ) -> None:
        self.comment = comment
        self.is_anonymous = is_anonymous

class DummyGradeDistribution:
    def __init__(
        self,
        year: str,
        a_plus_rate: float,
        a_rate: float,
        b_rate: float,
        c_or_lower_rate: float,
    ) -> None:
        self.year = year
        self.a_plus_rate = a_plus_rate
        self.a_rate = a_rate
        self.b_rate = b_rate
        self.c_or_lower_rate = c_or_lower_rate

def test_list_my_courses_returns_teacher_courses() -> None:
    course1 = DummyCourse("CSIE2110", "資料結構")
    course2 = DummyCourse("CSIE3140", "軟體工程")

    portal = TeacherPortal(courses=[course1, course2])

    result = portal.list_my_courses()

    assert result == [course1, course2]


def test_list_my_courses_returns_empty_list_when_no_courses() -> None:
    portal = TeacherPortal()

    result = portal.list_my_courses()

    assert result == []


def test_list_my_courses_returns_copy_not_reference() -> None:
    course1 = DummyCourse("CSIE2110", "資料結構")
    portal = TeacherPortal(courses=[course1])

    result = portal.list_my_courses()
    result.clear()

    assert portal.list_my_courses() == [course1]


def test_get_course_review_statistics_returns_four_dimension_average() -> None:
    portal = TeacherPortal()

    reviews = [
        DummyReview(teaching_quality=5, content_depth=4, workload=3, grading_sweetness=4),
        DummyReview(teaching_quality=4, content_depth=5, workload=3, grading_sweetness=4),
    ]

    result = portal.get_course_review_statistics(reviews)

    assert result == {
        "teaching_quality": 4.5,
        "content_depth": 4.5,
        "workload": 3.0,
        "grading_sweetness": 4.0,
    }


def test_get_course_review_statistics_returns_zero_when_no_reviews() -> None:
    portal = TeacherPortal()

    result = portal.get_course_review_statistics([])

    assert result == {
        "teaching_quality": 0.0,
        "content_depth": 0.0,
        "workload": 0.0,
        "grading_sweetness": 0.0,
    }


def test_get_course_review_statistics_raises_error_for_invalid_score() -> None:
    portal = TeacherPortal()

    reviews = [
        DummyReview(teaching_quality=6, content_depth=4, workload=3, grading_sweetness=4),
    ]

    with pytest.raises(ValueError):
        portal.get_course_review_statistics(reviews)


def test_get_course_review_statistics_accepts_zero_scores() -> None:
    """ReviewRecord defaults the four dimension scores to 0; a teacher
    dashboard that includes a "no-detail" review must not 500. Pre-fix
    the bound was ``score < 1`` which crashed on the default rows."""
    portal = TeacherPortal()
    reviews = [
        DummyReview(teaching_quality=0, content_depth=0, workload=0, grading_sweetness=0),
        DummyReview(teaching_quality=4, content_depth=5, workload=3, grading_sweetness=4),
    ]
    result = portal.get_course_review_statistics(reviews)
    # Mean of the two reviews per dimension.
    assert result["teaching_quality"] == 2.0
    assert result["content_depth"] == 2.5
    assert result["workload"] == 1.5
    assert result["grading_sweetness"] == 2.0


def test_get_course_review_statistics_rejects_negative_score() -> None:
    portal = TeacherPortal()
    reviews = [
        DummyReview(teaching_quality=-1, content_depth=3, workload=3, grading_sweetness=3),
    ]
    with pytest.raises(ValueError):
        portal.get_course_review_statistics(reviews)

def test_list_anonymous_review_comments_returns_anonymous_comments() -> None:
    portal = TeacherPortal()

    reviews = [
        DummyReviewWithComment("作業很多，但學到很多", is_anonymous=True),
        DummyReviewWithComment("老師講解清楚", is_anonymous=True),
    ]

    result = portal.list_anonymous_review_comments(reviews)

    assert result == [
        "作業很多，但學到很多",
        "老師講解清楚",
    ]


def test_list_anonymous_review_comments_filters_non_anonymous_comments() -> None:
    portal = TeacherPortal()

    reviews = [
        DummyReviewWithComment("匿名心得", is_anonymous=True),
        DummyReviewWithComment("非匿名心得", is_anonymous=False),
    ]

    result = portal.list_anonymous_review_comments(reviews)

    assert result == ["匿名心得"]


def test_list_anonymous_review_comments_ignores_empty_comments() -> None:
    portal = TeacherPortal()

    reviews = [
        DummyReviewWithComment("", is_anonymous=True),
        DummyReviewWithComment("有內容的心得", is_anonymous=True),
    ]

    result = portal.list_anonymous_review_comments(reviews)

    assert result == ["有內容的心得"]

def test_get_grade_trend_returns_yearly_grade_distribution() -> None:
    portal = TeacherPortal()

    records = [
        DummyGradeDistribution("111-1", 0.15, 0.35, 0.30, 0.20),
        DummyGradeDistribution("112-1", 0.20, 0.40, 0.25, 0.15),
    ]

    result = portal.get_grade_trend(records)

    assert result == [
        {
            "year": "111-1",
            "a_plus_rate": 0.15,
            "a_rate": 0.35,
            "b_rate": 0.30,
            "c_or_lower_rate": 0.20,
        },
        {
            "year": "112-1",
            "a_plus_rate": 0.20,
            "a_rate": 0.40,
            "b_rate": 0.25,
            "c_or_lower_rate": 0.15,
        },
    ]


def test_get_grade_trend_returns_empty_when_no_records() -> None:
    portal = TeacherPortal()

    result = portal.get_grade_trend([])

    assert result == []


def test_get_grade_trend_raises_error_when_rates_do_not_sum_to_one() -> None:
    portal = TeacherPortal()

    records = [
        DummyGradeDistribution("112-1", 0.5, 0.5, 0.5, 0.5),
    ]

    with pytest.raises(ValueError):
        portal.get_grade_trend(records)


def test_get_grade_trend_deduplicates_same_year_with_simple_mean() -> None:
    """A teacher who teaches two courses in the same term has two
    grade-distribution rows for that ``year``. The trend chart should
    fold them into a single point — otherwise the term shows up twice
    in the sidebar list."""
    portal = TeacherPortal()

    records = [
        # 112-2 has two rows (two different courses).
        DummyGradeDistribution("112-2", 0.10, 0.40, 0.30, 0.20),
        DummyGradeDistribution("112-2", 0.20, 0.40, 0.20, 0.20),
        # 113-1 has two rows too.
        DummyGradeDistribution("113-1", 0.18, 0.42, 0.30, 0.10),
        DummyGradeDistribution("113-1", 0.42, 0.28, 0.20, 0.10),
    ]

    result = portal.get_grade_trend(records)

    # One entry per distinct year, sorted ascending.
    assert [entry["year"] for entry in result] == ["112-2", "113-1"]
    # 112-2 a_plus_rate = mean(0.10, 0.20) = 0.15
    assert result[0]["a_plus_rate"] == pytest.approx(0.15)
    assert result[0]["a_rate"] == pytest.approx(0.40)
    assert result[0]["b_rate"] == pytest.approx(0.25)
    assert result[0]["c_or_lower_rate"] == pytest.approx(0.20)
    # 113-1 a_plus_rate = mean(0.18, 0.42) = 0.30
    assert result[1]["a_plus_rate"] == pytest.approx(0.30)


def test_get_grade_trend_sorts_years_ascending_regardless_of_input_order() -> None:
    portal = TeacherPortal()

    records = [
        DummyGradeDistribution("113-1", 0.20, 0.40, 0.30, 0.10),
        DummyGradeDistribution("111-1", 0.10, 0.40, 0.30, 0.20),
        DummyGradeDistribution("112-2", 0.15, 0.40, 0.30, 0.15),
    ]

    result = portal.get_grade_trend(records)

    assert [entry["year"] for entry in result] == ["111-1", "112-2", "113-1"]


def test_get_grade_trend_uses_enrolled_count_weight_when_available() -> None:
    """If records carry ``enrolled_count``, the aggregation should be
    a weighted mean — a 200-student section dominates a 20-student one."""
    portal = TeacherPortal()

    big = DummyGradeDistribution("113-1", 0.50, 0.30, 0.10, 0.10)
    big.enrolled_count = 200
    small = DummyGradeDistribution("113-1", 0.10, 0.30, 0.30, 0.30)
    small.enrolled_count = 20

    result = portal.get_grade_trend([big, small])

    # Weighted: (0.50 * 200 + 0.10 * 20) / 220 = 102 / 220 ≈ 0.4636
    assert result[0]["a_plus_rate"] == pytest.approx((0.50 * 200 + 0.10 * 20) / 220)
