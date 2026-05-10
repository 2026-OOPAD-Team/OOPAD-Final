import pytest

from domain.core.course import ElectiveCourse, GeneralEduCourse, RequiredCourse
from domain.core.teacher import Teacher


@pytest.fixture
def sample_teacher():
    """Provides a valid Teacher instance for course testing."""
    return Teacher(
        name="林軒田",
        email="htlin@csie.ntu.edu.tw",
        department="CSIE",
        title="教授"
    )

@pytest.fixture
def course_instances(sample_teacher):
    """Provides an instance of each course type for testing."""
    common_args = {
        "code": "TEST101",
        "name": "測試課程",
        "credits": 3,
        "timeslots": (),
        "prereqs": (),
        "teacher": sample_teacher  # Now receiving a valid Teacher object
    }
    return [
        RequiredCourse(**common_args),
        ElectiveCourse(**common_args),
        GeneralEduCourse(**common_args)
    ]

## --- Contract Tests ---

def test_all_subclasses_implement_get_workload(course_instances):
    """Requirement: Verify all 3 course subclasses implement get_workload()"""
    for course in course_instances:
        # If not implemented, this would raise a TypeError on instantiation
        # (due to @abstractmethod) or a NotImplementedError if called.
        try:
            course.get_workload()
        except NotImplementedError:
            pytest.fail(f"{type(course).__name__} did not implement get_workload()")

def test_get_workload_return_type_is_float(course_instances):
    """Requirement: Verify return type is float"""
    for course in course_instances:
        workload = course.get_workload()
        assert isinstance(workload, float)

def test_workload_values_are_non_negative(course_instances):
    """Requirement: Verify workload values are non-negative"""
    for course in course_instances:
        workload = course.get_workload()
        assert workload >= 0, f"{type(course).__name__} returned a negative workload: {workload}"
