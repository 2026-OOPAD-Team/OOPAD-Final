from domain.core.course import RequiredCourse
from domain.core.student import Student
from domain.planner.future_planner import FuturePlanner


def test_future_planner_prerequisites():
    teacher = None
    c1 = RequiredCourse(
        code="CS101", name="CS101", credits=3, timeslots=(), prereqs=(), teacher=teacher
    )
    c2 = RequiredCourse(
        code="CS102", name="CS102", credits=3, timeslots=(), prereqs=("CS101",), teacher=teacher
    )

    student = Student(
        student_id="41247006S", name="張呈義", department="CSIE", grade=2, enrolled_courses=[]
    )
    planner = FuturePlanner(student=student)

    planner.add_course(0, c2)
    errors = planner.validate_prerequisites()
    assert len(errors) == 1
    assert "CS101 尚未修習" in errors[0]

    planner.add_course(0, c1)
    errors = planner.validate_prerequisites()
    assert len(errors) == 1

    planner.remove_course(0, c2)
    planner.add_course(1, c2)
    errors = planner.validate_prerequisites()
    assert len(errors) == 0

def test_future_planner_credits():
    teacher = None
    c1 = RequiredCourse(
        code="CS101", name="CS101", credits=3, timeslots=(), prereqs=(), teacher=teacher
    )
    c2 = RequiredCourse(
        code="CS102", name="CS102", credits=4, timeslots=(), prereqs=(), teacher=teacher
    )

    student = Student(
        student_id="41247006S", name="張呈義", department="CSIE", grade=2, enrolled_courses=[]
    )
    planner = FuturePlanner(student=student)

    planner.add_course(0, c1)
    planner.add_course(1, c2)
    assert planner.get_total_credits() == 7
