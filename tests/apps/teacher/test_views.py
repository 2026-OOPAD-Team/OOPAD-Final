from unittest.mock import patch

import pytest
from django.contrib.auth.models import User
from django.urls import reverse

from apps.core.models import (
    CourseRecord,
    SyllabusAnnouncementRecord,
    TeacherRecord,
)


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

    No ``is_staff`` here on purpose: seeded teachers are not Django
    staff, so the fixture must mirror the production account shape.
    """
    user = User.objects.create_user(
        username=teacher_record.email,
        email=teacher_record.email,
        password="testpass",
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
    # The save bar has exactly one real save action. 儲存草稿 was removed:
    # no draft model exists, so that button committed the live record (and
    # EditCourseView.post notifies enrolled students on change via
    # _notify_course_updated) — a draft label over a publish action.
    assert "儲存" in html
    assert "儲存草稿" not in html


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
def test_syllabus_content_sync_targets_announcement_form(
    client,
    course_record: CourseRecord,
) -> None:
    """The content-sync listener must bind to the announcement form BY ID.

    The nav renders its logout <form> earlier in the DOM, so the old
    bare ``document.querySelector('form')`` grabbed that one instead —
    the hidden ``content`` input never filled and every publish bounced
    with 「公告內容不可為空白」 (teacher report).
    """
    url = reverse("teacher:syllabus", kwargs={"course_code": course_record.code})
    html = client.get(url).content.decode()
    assert 'id="announcement-form"' in html
    assert "getElementById('announcement-form')" in html
    assert "querySelector('form')" not in html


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

    # This is the teacher's OWN dashboard, not a public profile reached
    # from the review feed: no back-link, and the title says 教師儀表板.
    assert "返回評價總覽" not in html
    assert "教師儀表板" in html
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


@pytest.mark.django_db
def test_edit_course_view_renders_category_select(
    client,
    course_record: CourseRecord,
) -> None:
    url = reverse("teacher:edit", kwargs={"course_code": course_record.code})
    html = client.get(url).content.decode()
    # The form must let a teacher pick a category (previously absent, so
    # every created course was forced to 選修 and could never be fixed).
    assert 'name="category"' in html
    assert "必修" in html
    assert "通識" in html


@pytest.mark.django_db
def test_edit_course_view_persists_category(
    client,
    course_record: CourseRecord,
) -> None:
    url = reverse("teacher:edit", kwargs={"course_code": course_record.code})
    response = client.post(
        url,
        data={
            "code": course_record.code,
            "name": course_record.name,
            "category": "required",
            "classroom": "R101",
            "capacity": "50",
            "credits": "3",
            "add_rule": "不接受加簽",
        },
    )
    assert response.status_code == 302
    course_record.refresh_from_db()
    assert course_record.category == "required"


@pytest.mark.django_db
def test_create_course_view_persists_chosen_category(
    client,
    course_record: CourseRecord,
) -> None:
    response = client.post(
        reverse("teacher:create"),
        data={
            "code": "CSIE9998",
            "name": "通識新課",
            "english_name": "GE New",
            "credits": "2",
            "category": "ge",
            "classroom": "R1",
            "capacity": "60",
            "add_rule": "不接受加簽",
            "contact_email": "ge@ntnu.edu.tw",
        },
    )
    assert response.status_code == 302
    assert CourseRecord.objects.get(code="CSIE9998").category == "ge"


@pytest.mark.django_db
def test_teacher_dashboard_teaching_eval_card_shows_rating_when_reviewed(
    client,
    teacher_record: TeacherRecord,
) -> None:
    from apps.core.models import StudentRecord
    from apps.reviews.models import ReviewRecord

    course = CourseRecord.objects.create(
        code="CSIE7001", name="評鑑課", credits=3, teacher=teacher_record,
        category="required", timeslots=[{"day": 1, "period": 3}],
    )
    student = StudentRecord.objects.create(
        student_id="d01", name="評分生", department="CSIE", grade=2,
    )
    ReviewRecord.objects.create(
        course=course, author=student, semester="113-1", rating=5,
        body="x", teaching_quality=4, content_depth=4, workload=2,
        grading_sweetness=4,
    )
    response = client.get(reverse("teacher:dashboard"))
    assert response.status_code == 200
    # 教學評鑑 headline used to read a non-existent dict key and render
    # blank for every teacher. It now shows the real overall rating.
    assert response.context["overall_rating"] > 0
    assert f"{response.context['overall_rating']}" in response.content.decode()


@pytest.mark.django_db
def test_teacher_dashboard_teaching_eval_card_handles_no_reviews(
    client,
    teacher_record: TeacherRecord,
) -> None:
    CourseRecord.objects.create(
        code="CSIE7002", name="無評鑑課", credits=3, teacher=teacher_record,
        category="required", timeslots=[{"day": 2, "period": 3}],
    )
    response = client.get(reverse("teacher:dashboard"))
    assert response.status_code == 200
    assert "尚無評價" in response.content.decode()


@pytest.mark.django_db
def test_create_course_view_rejects_hijack_of_other_teachers_code(
    client,
    teacher_record: TeacherRecord,
) -> None:
    """A logged-in teacher must not be able to overwrite a course
    that belongs to a different teacher by re-using its code.

    Pre-fix: ``CourseRecord.objects.update_or_create(code=code, ...)``
    silently re-assigned ``teacher`` to the attacker. The view now
    re-renders the form with a styled error (HTTP 200) and leaves the
    original row's owner untouched.
    """
    other_teacher = TeacherRecord.objects.create(
        name="他校老師",
        email="other@ntnu.edu.tw",
        department="EE",
        title="副教授",
    )
    victim = CourseRecord.objects.create(
        code="CSIE7777",
        name="他人的課",
        credits=3,
        teacher=other_teacher,
        category="elective",
    )

    response = client.post(
        reverse("teacher:create"),
        data={
            "code": victim.code,
            "name": "改名",
            "credits": "3",
            "category": "elective",
            "capacity": "10",
        },
    )
    html = response.content.decode()

    assert response.status_code == 200
    assert "此課程代碼已由其他教師使用" in html
    # The attacker's input must be preserved in the re-rendered form.
    assert "改名" in html

    victim.refresh_from_db()
    assert victim.teacher_id == other_teacher.id
    assert victim.name == "他人的課"


@pytest.mark.django_db
def test_create_course_view_rejects_malformed_timeslots(
    client,
    teacher_record: TeacherRecord,
) -> None:
    """Malformed timeslots JSON re-renders the form with an error;
    previously any parseable JSON was silently written into
    ``CourseRecord.timeslots`` (then later, a bare-text 400 page).
    """
    response = client.post(
        reverse("teacher:create"),
        data={
            "code": "CSIE8888",
            "name": "驗證測試",
            "credits": "3",
            "category": "elective",
            "capacity": "10",
            # Missing period_end; day out of range.
            "timeslots": '[{"day": 99, "period_start": "1"}]',
        },
    )
    html = response.content.decode()

    assert response.status_code == 200
    assert "上課時間格式不正確" in html
    # Submitted values survive the error round-trip.
    assert "驗證測試" in html
    assert not CourseRecord.objects.filter(code="CSIE8888").exists()


@pytest.mark.django_db
def test_edit_course_view_rejects_malformed_timeslots(
    client,
    course_record: CourseRecord,
) -> None:
    url = reverse("teacher:edit", kwargs={"course_code": course_record.code})

    response = client.post(
        url,
        data={
            "code": course_record.code,
            "name": course_record.name,
            "classroom": "Room 101",
            "capacity": "60",
            "timeslots": '{"not": "a list"}',
        },
    )
    html = response.content.decode()

    assert response.status_code == 200
    assert "上課時間格式不正確" in html

    # Nothing was persisted by the failed POST.
    course_record.refresh_from_db()
    assert course_record.classroom == ""
    assert course_record.capacity == 0


@pytest.mark.django_db
def test_dashboard_url_is_explicitly_at_dashboard_path() -> None:
    """The prod browser audit URL ``/teacher/dashboard/`` must resolve.

    Pinned here so a future urls.py refactor can't silently re-collapse
    the dashboard back onto the bare ``/teacher/`` root.
    """
    assert reverse("teacher:dashboard") == "/teacher/dashboard/"


@pytest.mark.django_db
def test_courses_list_url_is_routed() -> None:
    assert reverse("teacher:courses") == "/teacher/courses/"


@pytest.mark.django_db
def test_syllabus_audit_url_resolves(course_record: CourseRecord) -> None:
    """``/teacher/syllabus/<code>/`` must point at SyllabusView."""
    assert (
        reverse("teacher:syllabus", kwargs={"course_code": course_record.code})
        == f"/teacher/syllabus/{course_record.code}/"
    )
