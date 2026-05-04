from unittest.mock import patch

import pytest
from django.urls import reverse

from apps.core.models import CourseRecord, TeacherRecord


@pytest.fixture
def teacher_record() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="周老師",
        email="teacher@ntnu.edu.tw",
        department="CSIE",
        title="教授",
    )


@pytest.fixture
def course_record(teacher_record: TeacherRecord) -> CourseRecord:
    return CourseRecord.objects.create(
        code="CSIE3140",
        name="軟體工程",
        credits=3,
        teacher=teacher_record,
        category="elective",
    )


@pytest.mark.django_db
def test_edit_course_view_loads(client, course_record: CourseRecord) -> None:
    url = reverse("teacher:edit", kwargs={"course_code": course_record.code})

    response = client.get(url)

    assert response.status_code == 200
    assert "教師端" in response.content.decode()


@pytest.mark.django_db
def test_edit_course_view_contains_uc18_fields(client, course_record: CourseRecord) -> None:
    url = reverse("teacher:edit", kwargs={"course_code": course_record.code})

    response = client.get(url)
    html = response.content.decode()

    assert "上課時間" in html
    assert "教室" in html
    assert "修課上限" in html
    assert "加簽規則" in html
    assert "儲存並通知學生" in html


@pytest.mark.django_db
def test_edit_course_view_displays_course_code_from_url(client, course_record: CourseRecord) -> None:
    url = reverse("teacher:edit", kwargs={"course_code": course_record.code})

    response = client.get(url)
    html = response.content.decode()

    assert "CSIE3140" in html


@pytest.mark.django_db
def test_edit_course_view_accepts_post(client, course_record: CourseRecord) -> None:
    url = reverse("teacher:edit", kwargs={"course_code": course_record.code})

    response = client.post(
        url,
        data={
            "code": course_record.code,
            "classroom": "Room 101",
            "capacity": "60",
            "add_rule": "依年級優先加簽",
            "action": "publish",
        },
    )

    assert response.status_code == 302


@pytest.mark.django_db
def test_edit_course_view_calls_teacher_portal_edit_course_info(
    client,
    course_record: CourseRecord,
) -> None:
    url = reverse("teacher:edit", kwargs={"course_code": course_record.code})

    with patch("apps.teacher.views.TeacherPortal") as portal_class:
        portal = portal_class.return_value

        response = client.post(
            url,
            data={
                "code": course_record.code,
                "classroom": "Room 101",
                "capacity": "60",
                "add_rule": "依年級優先加簽",
                "action": "publish",
            },
        )

    assert response.status_code == 302
    portal.edit_course_info.assert_called_once()


@pytest.mark.django_db
def test_edit_course_view_displays_course_record_from_database(
    client,
    course_record: CourseRecord,
) -> None:
    url = reverse("teacher:edit", kwargs={"course_code": course_record.code})

    response = client.get(url)
    html = response.content.decode()

    assert response.status_code == 200
    assert "CSIE3140" in html
    assert "軟體工程" in html