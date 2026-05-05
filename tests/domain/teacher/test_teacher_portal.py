import pytest

from domain.teacher.teacher_portal import TeacherPortal


class DummyCourse:
    def __init__(self, code: str, name: str) -> None:
        self.code = code
        self.name = name

class DummyTeacher:
    def __init__(self, courses=None) -> None:
        self.courses = courses or []

class DummyStudent:
    def __init__(self) -> None:
        self.notifications = []

    def notify(self, message: str) -> None:
        self.notifications.append(message)


class DummyCourseWithStudents:
    def __init__(self, code: str, name: str, students=None) -> None:
        self.code = code
        self.name = name
        self.students = students or []
        self.is_published = False

class DummyEditableCourse:
    def __init__(
        self,
        code: str,
        name: str,
        time_slot: str = "",
        classroom: str = "",
        capacity: int = 0,
        add_rule: str = "",
    ) -> None:
        self.code = code
        self.name = name
        self.time_slot = time_slot
        self.classroom = classroom
        self.capacity = capacity
        self.add_rule = add_rule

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
    teacher = DummyTeacher(courses=[course1, course2])

    portal = TeacherPortal(teacher)

    result = portal.list_my_courses()

    assert result == [course1, course2]


def test_list_my_courses_returns_empty_list_when_teacher_has_no_courses() -> None:
    teacher = DummyTeacher(courses=[])

    portal = TeacherPortal(teacher)

    result = portal.list_my_courses()

    assert result == []


def test_list_my_courses_raises_error_when_teacher_has_no_courses_attribute() -> None:
    teacher = object()

    portal = TeacherPortal(teacher)

    with pytest.raises(AttributeError):
        portal.list_my_courses()

def test_publish_course_info_marks_course_as_published() -> None:
    teacher = DummyTeacher()
    course = DummyCourseWithStudents("CSIE3140", "軟體工程")

    portal = TeacherPortal(teacher)

    portal.publish_course_info(course)

    assert course.is_published is True


def test_publish_course_info_notifies_enrolled_students() -> None:
    student1 = DummyStudent()
    student2 = DummyStudent()
    course = DummyCourseWithStudents(
        "CSIE3140",
        "軟體工程",
        students=[student1, student2],
    )
    teacher = DummyTeacher()

    portal = TeacherPortal(teacher)

    portal.publish_course_info(course)

    assert student1.notifications == ["課程 軟體工程 已發布"]
    assert student2.notifications == ["課程 軟體工程 已發布"]


def test_publish_course_info_raises_error_when_course_has_no_students_attribute() -> None:
    teacher = DummyTeacher()
    course = DummyCourse("CSIE3140", "軟體工程")

    portal = TeacherPortal(teacher)

    with pytest.raises(AttributeError):
        portal.publish_course_info(course)

def test_edit_course_info_updates_course_fields() -> None:
    teacher = DummyTeacher()
    course = DummyEditableCourse("CSIE3140", "軟體工程")

    portal = TeacherPortal(teacher)

    portal.edit_course_info(
        course,
        time_slot="Monday 09:00-12:00",
        classroom="Room 101",
        capacity=60,
        add_rule="依年級優先加簽",
    )

    assert course.time_slot == "Monday 09:00-12:00"
    assert course.classroom == "Room 101"
    assert course.capacity == 60
    assert course.add_rule == "依年級優先加簽"


def test_edit_course_info_allows_partial_update() -> None:
    teacher = DummyTeacher()
    course = DummyEditableCourse(
        "CSIE3140",
        "軟體工程",
        time_slot="Monday 09:00-12:00",
        classroom="Room 101",
        capacity=60,
        add_rule="依年級優先加簽",
    )

    portal = TeacherPortal(teacher)

    portal.edit_course_info(
        course,
        classroom="Room 202",
        capacity=80,
    )

    assert course.time_slot == "Monday 09:00-12:00"
    assert course.classroom == "Room 202"
    assert course.capacity == 80
    assert course.add_rule == "依年級優先加簽"


def test_edit_course_info_raises_error_when_capacity_is_negative() -> None:
    teacher = DummyTeacher()
    course = DummyEditableCourse("CSIE3140", "軟體工程")

    portal = TeacherPortal(teacher)

    with pytest.raises(ValueError):
        portal.edit_course_info(course, capacity=-1)

def test_create_course_adds_course_to_teacher_courses() -> None:
    teacher = DummyTeacher()
    portal = TeacherPortal(teacher)

    course = portal.create_course(
        code="CSIE3140",
        name="軟體工程",
        time_slot="Monday 09:00-12:00",
        classroom="Room 101",
        capacity=60,
        add_rule="依年級優先加簽",
    )

    assert course in teacher.courses
    assert course.code == "CSIE3140"
    assert course.name == "軟體工程"
    assert course.time_slot == "Monday 09:00-12:00"
    assert course.classroom == "Room 101"
    assert course.capacity == 60
    assert course.add_rule == "依年級優先加簽"


def test_create_course_raises_error_when_capacity_is_negative() -> None:
    teacher = DummyTeacher()
    portal = TeacherPortal(teacher)

    with pytest.raises(ValueError):
        portal.create_course(
            code="CSIE3140",
            name="軟體工程",
            time_slot="Monday 09:00-12:00",
            classroom="Room 101",
            capacity=-1,
            add_rule="依年級優先加簽",
        )


def test_create_course_raises_error_when_code_is_empty() -> None:
    teacher = DummyTeacher()
    portal = TeacherPortal(teacher)

    with pytest.raises(ValueError):
        portal.create_course(
            code="",
            name="軟體工程",
            time_slot="Monday 09:00-12:00",
            classroom="Room 101",
            capacity=60,
            add_rule="依年級優先加簽",
        )

def test_get_course_review_statistics_returns_four_dimension_average() -> None:
    teacher = DummyTeacher()
    portal = TeacherPortal(teacher)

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
    teacher = DummyTeacher()
    portal = TeacherPortal(teacher)

    result = portal.get_course_review_statistics([])

    assert result == {
        "teaching_quality": 0.0,
        "content_depth": 0.0,
        "workload": 0.0,
        "grading_sweetness": 0.0,
    }


def test_get_course_review_statistics_raises_error_for_invalid_score() -> None:
    teacher = DummyTeacher()
    portal = TeacherPortal(teacher)

    reviews = [
        DummyReview(teaching_quality=6, content_depth=4, workload=3, grading_sweetness=4),
    ]

    with pytest.raises(ValueError):
        portal.get_course_review_statistics(reviews)

def test_list_anonymous_review_comments_returns_anonymous_comments() -> None:
    teacher = DummyTeacher()
    portal = TeacherPortal(teacher)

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
    teacher = DummyTeacher()
    portal = TeacherPortal(teacher)

    reviews = [
        DummyReviewWithComment("匿名心得", is_anonymous=True),
        DummyReviewWithComment("非匿名心得", is_anonymous=False),
    ]

    result = portal.list_anonymous_review_comments(reviews)

    assert result == ["匿名心得"]


def test_list_anonymous_review_comments_ignores_empty_comments() -> None:
    teacher = DummyTeacher()
    portal = TeacherPortal(teacher)

    reviews = [
        DummyReviewWithComment("", is_anonymous=True),
        DummyReviewWithComment("有內容的心得", is_anonymous=True),
    ]

    result = portal.list_anonymous_review_comments(reviews)

    assert result == ["有內容的心得"]

def test_get_grade_trend_returns_yearly_grade_distribution() -> None:
    teacher = DummyTeacher()
    portal = TeacherPortal(teacher)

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
    teacher = DummyTeacher()
    portal = TeacherPortal(teacher)

    result = portal.get_grade_trend([])

    assert result == []


def test_get_grade_trend_raises_error_when_rates_do_not_sum_to_one() -> None:
    teacher = DummyTeacher()
    portal = TeacherPortal(teacher)

    records = [
        DummyGradeDistribution("112-1", 0.5, 0.5, 0.5, 0.5),
    ]

    with pytest.raises(ValueError):
        portal.get_grade_trend(records)
