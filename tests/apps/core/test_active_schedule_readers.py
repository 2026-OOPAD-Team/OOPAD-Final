"""The last four readers of the unscoped "active enrollment" query.

``tests/apps/planner/test_active_schedule_scope.py`` gave the student's
active schedule ONE definition — ``apps.planner.services.active_enrollments``:
this term's ``PLANNED`` + ``ENROLLED`` rows — and routed the planner, the
home page, search, 批次加課 and the calendar export through it. Four
readers kept their own open-coded copy without a ``semester`` clause, so
each of them reports a finished term's rows as if they were current. That
is harmless while the configured term is the one everybody's rows carry,
and wrong for nearly every student the morning the site rolls to 115-1.

What each one gets wrong:

1. ``core.NotificationsView`` disagrees with the publish side. Its own
   docstring says the recipient set must match the count the teacher is
   shown when publishing (``teacher.SyllabusView.enrolled_count``), and
   that count IS scoped. A student whose only row for the course is a
   past-term ``PLANNED`` therefore receives an announcement the teacher
   was told would reach nobody.
2. ``reviews.CourseDetailView`` renders its count against
   ``CourseRecord.capacity`` as 「N / M 人」. Counting every term shows
   4 / 2 on a course whose search card — scoped in the previous batch —
   shows 0 / 2 for the same seats.
3. ``reviews.WantedBoardView`` ranks 徵求評價 by live enrollment, so
   all-time popularity decides the board instead of this term's.
4. ``core.services.current_term_courses`` is named for the current term
   and filters ``ENROLLED`` with no ``semester`` clause.

Counts 2 and 3 are about a COURSE, not about one student, so they follow
the convention the previous batch set for the search card and the
teacher-side counts: current term only, because they are read against
``CourseRecord.capacity``, a per-term number that
``EnrollView._eligibility_gate`` compares against current-term rows.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from apps.core import semester as current_semester
from apps.core.models import (
    CourseRecord,
    StudentCourseEnrollmentRecord,
    StudentRecord,
    SyllabusAnnouncementRecord,
    TeacherRecord,
)
from apps.courses.views import _compute_annotated_courses_with_stats

pytestmark = pytest.mark.django_db

PAST_SEMESTER = "112-1"

DETAIL_CODE = "RDR0001"
# 徵求評價 board: the all-time favourite versus the course actually
# running this term. Codes are ordered so the unscoped ranking (which
# ties-breaks on code) cannot accidentally produce the right answer.
PAST_POPULAR_CODE = "RDR0002"
NOW_POPULAR_CODE = "RDR0003"


def _teacher(email: str = "readers@example.edu") -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="讀取教授", email=email, department="CSIE", title="教授",
    )


def _course(teacher, code, name, *, capacity=40) -> CourseRecord:
    return CourseRecord.objects.create(
        code=code, name=name, credits=3, teacher=teacher,
        category="elective", timeslots=[{"day": 1, "period": 3}],
        capacity=capacity,
    )


def _student(student_id: str = "rd100", name: str = "讀取學生") -> StudentRecord:
    return StudentRecord.objects.create(
        student_id=student_id, name=name, department="CSIE", grade=3,
    )


def _login(client: Client, student: StudentRecord) -> None:
    client.force_login(
        User.objects.create_user(username=student.student_id, password="x"),
    )


def _login_teacher(client: Client, teacher: TeacherRecord) -> None:
    client.force_login(
        User.objects.create_user(
            username=teacher.email, email=teacher.email, password="pw",
        ),
    )


def _row(student, course, *, semester=None, status=None):
    return StudentCourseEnrollmentRecord.objects.create(
        student=student,
        course=course,
        semester=semester or current_semester.CODE,
        status=status or StudentCourseEnrollmentRecord.Status.ENROLLED,
    )


def _announce(course: CourseRecord) -> SyllabusAnnouncementRecord:
    return SyllabusAnnouncementRecord.objects.create(
        course=course,
        change_type="grading",
        content="評分比例調整為期中 40%、期末 60%。",
        published=True,
    )


# ---------------------------------------------------------------------------
# 1. UC-19 notifications must agree with the publish-side recipient count
# ---------------------------------------------------------------------------


def test_notifications_agree_with_the_publish_side_recipient_count(client):
    """A past-term PLANNED row is not a recipient on either side."""
    teacher = _teacher()
    course = _course(teacher, DETAIL_CODE, "作業系統")
    student = _student()
    _row(
        student, course,
        semester=PAST_SEMESTER,
        status=StudentCourseEnrollmentRecord.Status.PLANNED,
    )
    _announce(course)

    _login_teacher(client, teacher)
    recipients = client.get(
        reverse("teacher:syllabus", kwargs={"course_code": course.code}),
    ).context["enrolled_count"]

    client.logout()
    _login(client, student)
    total = client.get(reverse("core:notifications")).context["total_count"]

    assert recipients == 0, "the publish side was scoped in the previous batch"
    assert total == recipients


def test_notifications_still_deliver_for_a_current_term_row(client):
    """Scoping must not silence the announcement it is meant to deliver."""
    teacher = _teacher()
    course = _course(teacher, DETAIL_CODE, "作業系統")
    student = _student()
    _row(
        student, course,
        status=StudentCourseEnrollmentRecord.Status.PLANNED,
    )
    _announce(course)

    _login(client, student)
    context = client.get(reverse("core:notifications")).context

    assert context["total_count"] == 1
    assert context["buckets"][0]["items"][0]["course_code"] == DETAIL_CODE


# ---------------------------------------------------------------------------
# 2. Course detail 「N / M 人」 must agree with the search card
# ---------------------------------------------------------------------------


def test_course_detail_enrolled_count_matches_the_search_card(client):
    """Same course, same seats: the two pages must print the same numerator."""
    teacher = _teacher()
    course = _course(teacher, DETAIL_CODE, "作業系統", capacity=2)
    for index in range(4):
        _row(
            _student(f"old{index}", f"往屆同學{index}"),
            course,
            semester=PAST_SEMESTER,
        )

    _, stats = _compute_annotated_courses_with_stats()
    detail = client.get(
        reverse("reviews:detail", kwargs={"course_code": course.code}),
    ).context

    assert stats[course.code]["enrolled"] == 0
    assert detail["enrolled_count"] == stats[course.code]["enrolled"]


def test_course_detail_enrolled_count_still_counts_this_term(client):
    """PLANNED and ENROLLED both hold a seat this term; COMPLETED does not."""
    teacher = _teacher()
    course = _course(teacher, DETAIL_CODE, "作業系統", capacity=2)
    _row(_student("now1", "本學期甲"), course)
    _row(
        _student("now2", "本學期乙"), course,
        status=StudentCourseEnrollmentRecord.Status.PLANNED,
    )
    _row(
        _student("done1", "已修畢"), course,
        status=StudentCourseEnrollmentRecord.Status.COMPLETED,
    )

    detail = client.get(
        reverse("reviews:detail", kwargs={"course_code": course.code}),
    ).context

    assert detail["enrolled_count"] == 2


# ---------------------------------------------------------------------------
# 3. 徵求評價 board ranks by THIS term's enrollment
# ---------------------------------------------------------------------------


def test_wanted_board_ranks_by_this_terms_enrollment(client):
    """An all-time favourite nobody is taking now must not head the board."""
    teacher = _teacher()
    past_favourite = _course(teacher, PAST_POPULAR_CODE, "往年熱門課")
    running_now = _course(teacher, NOW_POPULAR_CODE, "本學期熱門課")
    for index in range(3):
        _row(
            _student(f"alum{index}", f"校友{index}"),
            past_favourite,
            semester=PAST_SEMESTER,
        )
    _row(_student("here1", "在學生"), running_now)

    rows = client.get(reverse("reviews:wanted")).context["rows"]
    by_code = {row["code"]: row for row in rows}

    assert rows[0]["code"] == NOW_POPULAR_CODE
    assert by_code[NOW_POPULAR_CODE]["enrolled"] == 1
    assert by_code[PAST_POPULAR_CODE]["enrolled"] == 0


# ---------------------------------------------------------------------------
# 4. core.services must not offer a second definition of "on schedule"
# ---------------------------------------------------------------------------


def test_core_services_offers_no_second_active_schedule_definition():
    """``current_term_courses`` and its only caller are gone, not patched.

    Both were dead code (nothing imported ``student_record_to_domain``),
    and both encoded a THIRD reading of "the student's courses":
    ``ENROLLED`` only, every term. Keeping a scoped version in a shared
    services module would leave a plausible-looking helper next to
    ``active_enrollments`` that quietly disagrees with it about PLANNED
    rows — the exact trap that produced five copies of this query.
    """
    from apps.core import services as core_services

    assert not hasattr(core_services, "current_term_courses")
    assert not hasattr(core_services, "student_record_to_domain")
