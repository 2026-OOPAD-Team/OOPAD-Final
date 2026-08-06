"""F13 — the syllabus announcement form must not imply delivery it can't do.

Publishing an announcement only writes a ``SyllabusAnnouncementRecord`` that
the student ``/notifications/`` page reads (an in-app notification to the
enrolled students). There is no e-mail, push, or calendar integration in
the codebase, yet the form advertised "透過 App 推播、e-mail、Calendar 三管齊下"
and an "E-mail (N 收件人)" channel that asserted mail was sent, plus a
notify-target option for a non-existent 關注 (follow) model.

These tests pin the honest copy: only the in-app 站內通知 channel is live,
the non-delivering channels/targets are disabled and marked 尚未開放, and the
post-publish banner describes the real (in-app, enrolled-student) delivery.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.urls import reverse

from apps.core import semester as current_semester
from apps.core.models import (
    CourseRecord,
    StudentCourseEnrollmentRecord,
    StudentRecord,
    SyllabusAnnouncementRecord,
    TeacherRecord,
)


@pytest.fixture
def teacher() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="周老師", email="honest@ntnu.edu.tw", department="CSIE", title="教授",
    )


@pytest.fixture(autouse=True)
def teacher_login(client, teacher: TeacherRecord):
    user = User.objects.create_user(
        username=teacher.email, email=teacher.email, password="pw",
    )
    client.force_login(user)
    return user


@pytest.fixture
def course(teacher: TeacherRecord) -> CourseRecord:
    return CourseRecord.objects.create(
        code="ANN01", name="公告課", credits=3, teacher=teacher,
        category="elective",
    )


@pytest.mark.django_db
def test_form_drops_email_recipient_assertion(client, course: CourseRecord) -> None:
    url = reverse("teacher:syllabus", kwargs={"course_code": course.code})
    html = client.get(url).content.decode()
    # The "E-mail (N 收件人)" label asserted mail was actually delivered.
    assert "收件人" not in html
    # The "三管齊下" intro claimed push + mail + calendar all fire.
    assert "三管齊下" not in html


@pytest.mark.django_db
def test_non_delivering_channels_are_disabled(client, course: CourseRecord) -> None:
    url = reverse("teacher:syllabus", kwargs={"course_code": course.code})
    html = client.get(url).content.decode()
    # E-mail / calendar / course-page channels don't fire — must be disabled.
    assert 'value="email" disabled' in html
    assert 'value="calendar" disabled' in html
    assert 'value="course_page" disabled' in html
    # The real channel stays live and is labelled honestly.
    assert "站內通知" in html
    assert "尚未開放" in html


@pytest.mark.django_db
def test_follow_notify_targets_are_disabled(client, course: CourseRecord) -> None:
    url = reverse("teacher:syllabus", kwargs={"course_code": course.code})
    html = client.get(url).content.decode()
    # No Follow model exists, so 關注 targets can't be delivered to.
    assert 'value="following" disabled' in html
    assert 'value="both" disabled' in html


@pytest.mark.django_db
def test_published_banner_describes_in_app_delivery(
    client, course: CourseRecord,
) -> None:
    url = reverse("teacher:syllabus", kwargs={"course_code": course.code})
    html = client.get(f"{url}?published=1").content.decode()
    # Accurate: in-app notification to enrolled students, no mail claim.
    assert "站內通知" in html
    assert "選課學生" in html
    assert "收件人" not in html


@pytest.mark.django_db
def test_notifications_reach_current_takers_not_completed(
    client, course: CourseRecord,
) -> None:
    """The in-app announcement audience is the students currently taking the
    course (planned/enrolled), matching the teacher-side 收件 count. A student
    who has COMPLETED the course does not receive its syllabus-change
    notification."""
    SyllabusAnnouncementRecord.objects.create(
        course=course, change_type="grading", content="評分方式調整公告內容",
    )

    def _notifications_html_for(sid: str, status: str) -> str:
        student = StudentRecord.objects.create(
            student_id=sid, name=f"S{sid}", department="CSIE", grade=3,
        )
        StudentCourseEnrollmentRecord.objects.create(
            # The audience is the students on the course THIS term, the
            # same rule the teacher-side 收件 count applies, so the row
            # has to carry the configured term. A hardcoded literal made
            # the test assert delivery to a finished term's roster.
            student=student, course=course,
            semester=current_semester.CODE, status=status,
        )
        User.objects.create_user(username=sid, password="pw")
        client.force_login(User.objects.get(username=sid))
        return client.get(reverse("core:notifications")).content.decode()

    enrolled_html = _notifications_html_for(
        "enr01", StudentCourseEnrollmentRecord.Status.ENROLLED,
    )
    assert "評分方式調整公告內容" in enrolled_html

    completed_html = _notifications_html_for(
        "cmp01", StudentCourseEnrollmentRecord.Status.COMPLETED,
    )
    assert "評分方式調整公告內容" not in completed_html
