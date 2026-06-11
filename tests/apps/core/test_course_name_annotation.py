"""通識 course-name annotations render as hover info, not in the name.

Catalog names like 「西洋古典音樂 [ 97-105入學：藝術與美感 ；109起入學：
人文藝術 ]」 keep their stored form (source fidelity); display layers
show the base name and surface the bracket note via title attributes.
"""
from __future__ import annotations

import pytest
from django.test import Client

from apps.core.models import CourseRecord, TeacherRecord, split_course_annotation
from apps.core.services import course_record_to_domain

GE_NAME = (
    "西洋古典音樂 [ 97-105入學：藝術與美感 ；"
    "106-108入學：藝術與美感  ；109起入學：人文藝術 ]"
)
GE_NOTE = "97-105入學：藝術與美感 ；106-108入學：藝術與美感  ；109起入學：人文藝術"


def test_split_separates_name_and_admission_note() -> None:
    name, note = split_course_annotation(GE_NAME)
    assert name == "西洋古典音樂"
    assert note == GE_NOTE


def test_split_leaves_plain_names_alone() -> None:
    assert split_course_annotation("資料結構") == ("資料結構", "")
    # Brackets without an 入學 marker are part of the real name.
    assert split_course_annotation("專題 [進階]") == ("專題 [進階]", "")
    assert split_course_annotation("") == ("", "")


@pytest.mark.django_db
class TestDisplaySurfaces:
    def _seed_ge_course(self) -> CourseRecord:
        teacher = TeacherRecord.objects.create(
            name="蔡老師", email="ge@example.edu", department="GE", title="教授",
        )
        return CourseRecord.objects.create(
            code="01UG003", name=GE_NAME, credits=2, teacher=teacher,
            category="ge", timeslots=[{"day": 4, "period": 8}], capacity=60,
        )

    def test_record_properties_split_the_annotation(self) -> None:
        record = self._seed_ge_course()
        assert record.display_name == "西洋古典音樂"
        assert record.name_annotation == GE_NOTE

    def test_domain_course_carries_the_clean_name(self) -> None:
        course = course_record_to_domain(self._seed_ge_course())
        assert course.name == "西洋古典音樂"

    def test_search_card_shows_clean_name_with_hover_title(self) -> None:
        self._seed_ge_course()
        content = Client().get("/search/").content.decode()
        # Clean name in the card body, annotation only in the title attr.
        assert ">西洋古典音樂</p>" in content
        assert f'title="{GE_NOTE}"' in content

    def test_records_page_uses_display_name(self, client) -> None:
        from django.contrib.auth.models import User

        from apps.core.models import StudentCourseEnrollmentRecord, StudentRecord

        course = self._seed_ge_course()
        student = StudentRecord.objects.create(
            student_id="an001", name="註解學生", department="CSIE", grade=2,
        )
        user = User.objects.create_user(username=student.student_id, password="x")
        client.force_login(user)
        StudentCourseEnrollmentRecord.objects.create(
            student=student, course=course, semester="114-1",
            status=StudentCourseEnrollmentRecord.Status.COMPLETED,
        )
        content = client.get("/planner/records/").content.decode()
        assert ">西洋古典音樂</span>" in content
        assert f'title="{GE_NOTE}"' in content
