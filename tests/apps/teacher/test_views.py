from unittest.mock import patch

import pytest
from django.contrib.auth.models import User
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


@pytest.fixture(autouse=True)
def teacher_session(client, teacher_record: TeacherRecord):
    """Auto-log-in as the seeded teacher for every test in this module.

    TeacherOnlyMixin gates /teacher/* on a logged-in User whose
    username matches a TeacherRecord email. The default test client is
    anonymous, so without this fixture every test gets a 404.
    """
    user = User.objects.create_user(
        username=teacher_record.email,
        email=teacher_record.email,
        password="testpass",
        is_staff=True,
    )
    client.force_login(user)
    return user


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
    # Save bar contains both "儲存草稿" and "儲存"; the previous "儲存並通知學生 (95 人)"
    # label was UX-misleading (saving a course doesn't actually notify students — only
    # SyllabusView's "發布並推播" path does that), so the publish button now reads
    # plain "儲存". Keep the assertion on the standalone token so the test still
    # guards the existence of a real save action.
    assert "儲存" in html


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
def test_teacher_dashboard_shows_fallback_for_empty_profile_fields(
    client,
    teacher_record: TeacherRecord,
) -> None:
    """When ``research_fields`` / ``office`` / ``office_hours`` are blank,
    the dashboard must render the literal "— 尚未提供" fallback rather
    than leaving the label sitting next to an empty space."""
    assert teacher_record.research_fields == ""
    assert teacher_record.office == ""
    assert teacher_record.office_hours == ""

    response = client.get(reverse("teacher:dashboard"))
    html = response.content.decode()

    assert response.status_code == 200
    # One fallback per blank field — research / office / office hours.
    assert html.count("— 尚未提供") >= 3


@pytest.mark.django_db
def test_teacher_dashboard_hides_synthetic_scraper_email(client) -> None:
    """The scraper assigns ``<sha1>@scraped.ntnu.edu.tw`` to teachers
    whose real email is unknown. That placeholder must never reach the
    teacher's dashboard — show the fallback copy instead."""
    synthetic_email = "abcd1234@scraped.ntnu.edu.tw"
    TeacherRecord.objects.all().delete()  # remove autouse fixture row
    scraped_teacher = TeacherRecord.objects.create(
        name="無郵箱教師",
        email=synthetic_email,
        department="CSIE",
        title="教授",
    )
    user = User.objects.create_user(
        username=scraped_teacher.email,
        email=scraped_teacher.email,
        password="testpass",
    )
    client.force_login(user)

    response = client.get(reverse("teacher:dashboard"))
    html = response.content.decode()

    assert response.status_code == 200
    # The view-level helper must hide the synthetic placeholder.
    assert response.context["teacher_email_display"] == ""
    # The dashboard's e-mail field renders the fallback copy — pinned by
    # the surrounding monospace ``font-family`` style the email cell uses.
    assert "font-family: var(--font-mono);\">\n            — 尚未提供" in html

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
