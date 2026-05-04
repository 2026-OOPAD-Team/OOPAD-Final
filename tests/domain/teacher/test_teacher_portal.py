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
