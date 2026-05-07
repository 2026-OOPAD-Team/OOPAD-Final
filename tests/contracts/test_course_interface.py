"""Contract tests for BaseCourse domain interface.

Ensure all course subclasses implement required methods for filtering.
"""

from domain.core.course import RequiredCourse, ElectiveCourse, GeneralEduCourse
from domain.core.timeslot import TimeSlot


class TestCourseGetWorkloadMethod:
    """驗證 BaseCourse 及其子類有 get_workload() 方法"""

    def test_required_course_has_get_workload(self):
        """RequiredCourse 必須實作 get_workload()"""
        course = RequiredCourse(
            code="CS101",
            name="Introduction to CS",
            teacher_name="Prof. Smith",
            timeslots=[TimeSlot(day=1, period=1)],
        )
        assert hasattr(course, "get_workload"), (
            "RequiredCourse 缺少 get_workload() 方法。"
            "UC-1 Search max_workload 篩選需要此方法。"
        )
        workload = course.get_workload()
        assert isinstance(workload, float), (
            f"get_workload() 應回傳 float，但是 {type(workload)}"
        )

    def test_elective_course_has_get_workload(self):
        """ElectiveCourse 必須實作 get_workload()"""
        course = ElectiveCourse(
            code="CS201",
            name="Advanced CS",
            teacher_name="Prof. Jones",
            timeslots=[TimeSlot(day=2, period=2)],
        )
        assert hasattr(course, "get_workload"), (
            "ElectiveCourse 缺少 get_workload() 方法"
        )
        workload = course.get_workload()
        assert isinstance(workload, float), (
            f"get_workload() 應回傳 float，但是 {type(workload)}"
        )

    def test_general_edu_course_has_get_workload(self):
        """GeneralEduCourse 必須實作 get_workload()"""
        course = GeneralEduCourse(
            code="GEN101",
            name="General Education",
            teacher_name="Prof. Brown",
            timeslots=[TimeSlot(day=3, period=3)],
        )
        assert hasattr(course, "get_workload"), (
            "GeneralEduCourse 缺少 get_workload() 方法"
        )
        workload = course.get_workload()
        assert isinstance(workload, float), (
            f"get_workload() 應回傳 float，但是 {type(workload)}"
        )

    def test_get_workload_returns_non_negative_float(self):
        """get_workload() 應回傳非負浮點數"""
        course = RequiredCourse(
            code="CS301",
            name="Algorithms",
            teacher_name="Prof. White",
            timeslots=[TimeSlot(day=4, period=4)],
        )
        workload = course.get_workload()
        assert workload >= 0.0, (
            f"get_workload() 應回傳 ≥ 0 的值，但是 {workload}"
        )
