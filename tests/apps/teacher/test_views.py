from unittest.mock import patch

import pytest
from django.urls import reverse

from apps.core.models import CourseRecord, SyllabusAnnouncementRecord, TeacherRecord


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
def test_edit_course_view_displays_course_code_from_url(
    client,
    course_record: CourseRecord,
) -> None:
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

@pytest.mark.django_db
def test_syllabus_view_loads(client, course_record: CourseRecord) -> None:
    url = reverse("teacher:syllabus", kwargs={"course_code": course_record.code})

    response = client.get(url)

    assert response.status_code == 200
    assert "課綱" in response.content.decode()

@pytest.mark.django_db
def test_syllabus_view_contains_uc19_fields(client, course_record: CourseRecord) -> None:
    url = reverse("teacher:syllabus", kwargs={"course_code": course_record.code})

    response = client.get(url)
    html = response.content.decode()

    assert "評分" in html
    assert "教材" in html
    assert "通知" in html

@pytest.mark.django_db
def test_syllabus_view_displays_course_record_from_database(
    client,
    course_record: CourseRecord,
) -> None:
    url = reverse("teacher:syllabus", kwargs={"course_code": course_record.code})

    response = client.get(url)
    html = response.content.decode()

    assert response.status_code == 200
    assert course_record.code in html
    assert course_record.name in html

@pytest.mark.django_db
def test_syllabus_view_accepts_post(client, course_record: CourseRecord) -> None:
    url = reverse("teacher:syllabus", kwargs={"course_code": course_record.code})

    response = client.post(
        url,
        data={
            "change_type": "grading",
            "content": "期中 30%，期末 40%，專題 30%",
            "action": "publish",
        },
    )

    assert response.status_code == 302

@pytest.mark.django_db
def test_syllabus_view_calls_syllabus_update_publish(
    client,
    course_record: CourseRecord,
) -> None:
    url = reverse("teacher:syllabus", kwargs={"course_code": course_record.code})

    with patch("apps.teacher.views.SyllabusUpdate") as syllabus_update_class:
        syllabus_update = syllabus_update_class.return_value

        response = client.post(
            url,
            data={
                "change_type": "material",
                "content": "教材改為 Clean Architecture 第 1-3 章",
                "action": "publish",
            },
        )

    assert response.status_code == 302
    syllabus_update.publish.assert_called_once()

@pytest.mark.django_db
def test_syllabus_view_post_creates_announcement_record(
    client,
    course_record: CourseRecord,
) -> None:
    url = reverse("teacher:syllabus", kwargs={"course_code": course_record.code})

    response = client.post(
        url,
        data={
            "change_type": "material",
            "content": "教材改為 Clean Architecture 第 1-3 章",
            "action": "publish",
        },
    )

    assert response.status_code == 302

    announcement = SyllabusAnnouncementRecord.objects.get(course=course_record)
    assert announcement.change_type == "material"
    assert announcement.content == "教材改為 Clean Architecture 第 1-3 章"

@pytest.mark.django_db
def test_syllabus_view_displays_published_announcements(
    client,
    course_record: CourseRecord,
) -> None:
    SyllabusAnnouncementRecord.objects.create(
        course=course_record,
        change_type="grading",
        content="期中 30%，期末 40%，專題 30%",
    )

    url = reverse("teacher:syllabus", kwargs={"course_code": course_record.code})
    response = client.get(url)
    html = response.content.decode()

    assert response.status_code == 200
    assert "評分方式變更" in html
    assert "期中 30%，期末 40%，專題 30%" in html

@pytest.mark.django_db
def test_teacher_dashboard_view_loads(client) -> None:
    url = reverse("teacher:dashboard")

    response = client.get(url)

    assert response.status_code == 200
    html = response.content.decode()

    assert "返回評價總覽" in html
    assert "綜合評分" in html
    assert "評分分佈" in html
    assert "最新評語" in html
    assert "教學趨勢" in html

@pytest.mark.django_db
def test_create_course_view_loads(client, course_record: CourseRecord) -> None:
    url = reverse("teacher:create")

    response = client.get(url)

    assert response.status_code == 200
    assert "課程名稱" in response.content.decode()


@pytest.mark.django_db
def test_create_course_view_creates_course_record(
    client,
    course_record: CourseRecord,
) -> None:
    url = reverse("teacher:create")

    response = client.post(
        url,
        data={
            "code": "CSIE9999",
            "name": "測試新課程",
            "english_name": "Test New Course",
            "credits": "3",
            "category": "elective",
            "classroom": "測試教室",
            "capacity": "50",
            "add_rule": "不接受加簽",
            "contact_email": "test@ntnu.edu.tw",
            "office": "R999",
            "office_hours": "週一 10:00–12:00",
        },
    )

    assert response.status_code == 302
    assert CourseRecord.objects.filter(code="CSIE9999").exists()
