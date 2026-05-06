"""Test fixtures for UC-1 search tests.

IMPORTANT: Fixtures live at 2 levels — ORM and Domain.
- ORM fixtures (sample_courses, sample_student) create actual DB rows
- Domain fixtures (teacher, course_mon3, etc.) are in-memory objects for unit tests

Use ORM fixtures for integration tests (views layer).
Use domain fixtures for unit tests (filter logic).
All fixtures are auto-discovered by pytest and available in any test method.
"""
import pytest
from django.contrib.auth.models import User

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord
from domain.core.course import ElectiveCourse, RequiredCourse
from domain.core.student import Student
from domain.core.teacher import Teacher
from domain.core.timeslot import TimeSlot


@pytest.fixture
def sample_courses():
    """Create test courses in the database.

    Used for: Integration tests that need real CourseRecord data.
    Returns: List of 2 CourseRecord objects (from DB).
    """
    teacher = TeacherRecord.objects.create(
        name="Dr. Lin",
        email="drlin@example.com",
        department="CSIE",
        title="副教授"
    )

    course1 = CourseRecord.objects.create(
        code="CSIE2030",
        name="資料結構",
        credits=3,
        teacher=teacher,
        category="required",
        timeslots=[{"day": 1, "period": 3}],
    )

    course2 = CourseRecord.objects.create(
        code="CSIE2020",
        name="計算機組織",
        credits=3,
        teacher=teacher,
        category="elective",
        timeslots=[{"day": 2, "period": 5}],
    )

    return [course1, course2]


@pytest.fixture
def sample_student():
    """Create a test user and student in the database.

    Used for: Integration tests that need authentication (request.user).
    Creates: Both Django User and StudentRecord with matching IDs.
    """
    user = User.objects.create_user(
        username="s001",
        password="testpass123"
    )

    return StudentRecord.objects.create(
        student_id="s001",  # Must match User.username
        name="呂益鈞",
        department="CSIE",
        grade=2
    )


@pytest.fixture
def teacher() -> Teacher:
    """Create a reusable domain Teacher object (no DB).

    Used for: Unit tests of business logic (FilterStrategy, domain methods).
    Scope: Shared across all test files in this directory.
    """
    return Teacher(
        name="Dr. Lin",
        email="drlin@example.com",
        department="CSIE",
        title="副教授",
    )


@pytest.fixture
def course_mon3(teacher) -> RequiredCourse:
    """Create a Monday period 3 course (RequiredCourse, no DB).

    Used for: Testing ConflictFilter (conflicts with student enrolled in this slot).
    Timeslot: Monday, period 3.
    """
    return RequiredCourse(
        code="CSIE2030",
        name="資料結構",
        teacher=teacher,
        credits=3,
        timeslots=[TimeSlot(day=1, period=3)],
    )


@pytest.fixture
def course_tue5(teacher) -> ElectiveCourse:
    """Create a Tuesday period 5 course (ElectiveCourse, no DB).

    Used for: Testing that non-conflicting courses pass filters.
    Timeslot: Tuesday, period 5 (no conflict with course_mon3).
    """
    return ElectiveCourse(
        code="CSIE2020",
        name="計算機組織",
        teacher=teacher,
        credits=3,
        timeslots=[TimeSlot(day=2, period=5)],
    )


@pytest.fixture
def course_mon3_wed3(teacher) -> ElectiveCourse:
    """Create a course spanning multiple timeslots (no DB).

    Used for: Testing TimeSlotGridFilter with multi-slot courses.
    Timeslots: Monday period 3 AND Wednesday period 3.
    """
    return ElectiveCourse(
        code="CSIE3010",
        name="演算法設計",
        teacher=teacher,
        credits=3,
        timeslots=[TimeSlot(day=1, period=3), TimeSlot(day=3, period=3)],
    )


@pytest.fixture
def student_enrolled_mon3(course_mon3) -> Student:
    """Create a student enrolled in Monday period 3 course (no DB).

    Used for: Testing ConflictFilter (conflicts should be detected).
    Enrolled: Enrolled in course_mon3, so conflicts with it.
    """
    s = Student(student_id="s001", name="呂益鈞", department="CSIE", grade=2)
    s.enroll(course_mon3)
    return s
"""Test fixtures for SearchView and FilterStrategy tests.

This module provides two types of fixtures:

1. **ORM Fixtures** (Database persistence):
   - sample_courses: Creates CourseRecord rows in test DB
   - sample_student: Creates both Django User and StudentRecord rows in test DB
   - Use these for integration tests (view tests) that need actual database data

2. **Domain Fixtures** (Pure Python objects):
   - teacher, course_mon3, course_tue5, etc.: Domain objects without DB persistence
   - Use these for unit tests that test business logic directly
   - Shared across multiple test files for consistency

All fixtures are auto-discovered by pytest and available in any test method.
"""
import pytest
from django.contrib.auth.models import User

from apps.core.models import CourseRecord, StudentRecord, TeacherRecord
from domain.core.course import ElectiveCourse, RequiredCourse
from domain.core.student import Student
from domain.core.teacher import Teacher
from domain.core.timeslot import TimeSlot

# ============================================================================
# ORM Fixtures (Database fixtures for integration tests)
# ============================================================================

@pytest.fixture
def sample_courses():
    """Create test courses in the database.

    Used for: Integration tests that need real CourseRecord data.
    Returns: List of 2 CourseRecord objects (from DB).
    Cleanup: Auto-deleted by pytest after test completes.
    """
    teacher = TeacherRecord.objects.create(
        name="張教授",
        email="zhang@ntnu.edu.tw",
        department="CSIE",
        title="副教授"
    )

    course1 = CourseRecord.objects.create(
        code="CSIE2030",
        name="資料結構",
        credits=3,
        teacher=teacher,
        category="required",
        timeslots=[{"day": 1, "period": 3}],
    )

    course2 = CourseRecord.objects.create(
        code="CSIE2020",
        name="線性代數",
        credits=3,
        teacher=teacher,
        category="elective",
        timeslots=[{"day": 2, "period": 5}],
    )

    return [course1, course2]


@pytest.fixture
def sample_student():
    """Create a test user and student in the database.

    Used for: Integration tests that need authentication (request.user).
    Creates: Both Django User and StudentRecord with matching IDs.
    Returns: StudentRecord object.
    Note: Django User is created with username="s001", password="testpass123"
          to allow client.login(username="s001", password="testpass123").
    """
    User.objects.create_user(
        username="s001",
        password="testpass123"
    )

    return StudentRecord.objects.create(
        student_id="s001",  # Must match User.username
        name="呂益鈞",
        department="CSIE",
        grade=2
    )


# ============================================================================
# Domain Fixtures (Pure Python objects for unit tests)
# ============================================================================

@pytest.fixture
def teacher() -> Teacher:
    """Create a reusable domain Teacher object (no DB).

    Used for: Unit tests of business logic (FilterStrategy, domain methods).
    Scope: Shared across all test files in this directory.
    Note: Each test gets a fresh instance; not shared between tests.
    """
    return Teacher(
        name="張教授",
        email="zhang@ntnu.edu.tw",
        department="CSIE",
        title="副教授"
    )


@pytest.fixture
def course_mon3(teacher) -> RequiredCourse:
    """Create a Monday period 3 course (RequiredCourse, no DB).

    Used for: Testing ConflictFilter (conflicts with student enrolled in this slot).
    Timeslot: Monday, period 3.
    """
    return RequiredCourse(
        code="A001",
        name="課程A",
        credits=3,
        timeslots=(TimeSlot(day=1, period=3),),
        prereqs=(),
        teacher=teacher,
    )


@pytest.fixture
def course_tue5(teacher) -> ElectiveCourse:
    """Create a Tuesday period 5 course (ElectiveCourse, no DB).

    Used for: Testing that non-conflicting courses pass filters.
    Timeslot: Tuesday, period 5 (no conflict with course_mon3).
    """
    return ElectiveCourse(
        code="B001",
        name="課程B",
        credits=2,
        timeslots=(TimeSlot(day=2, period=5),),
        prereqs=(),
        teacher=teacher,
    )


@pytest.fixture
def course_mon3_wed3(teacher) -> ElectiveCourse:
    """Create a course spanning multiple timeslots (no DB).

    Used for: Testing TimeSlotGridFilter with multi-slot courses.
    Timeslots: Monday period 3 AND Wednesday period 3.
    Important: Matches course_mon3 on Monday, so conflicts detected on that day.
    """
    return ElectiveCourse(
        code="C001",
        name="課程C",
        credits=3,
        timeslots=(TimeSlot(day=1, period=3), TimeSlot(day=3, period=3)),
        prereqs=(),
        teacher=teacher,
    )


@pytest.fixture
def student_enrolled_mon3(course_mon3) -> Student:
    """Create a student enrolled in Monday period 3 course (no DB).

    Used for: Testing ConflictFilter (conflicts should be detected).
    Enrolled: Enrolled in course_mon3, so conflicts with it.
    """
    s = Student(student_id="s001", name="呂益鈞", department="CSIE", grade=2)
    s.enroll(course_mon3)
    return s
