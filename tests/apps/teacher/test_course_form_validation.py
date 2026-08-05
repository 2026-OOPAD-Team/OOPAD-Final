"""Authorization + input validation for the teacher course forms.

Two production defects are pinned here.

P3 — ``CreateCourseView`` guarded only against rows owned by *another*
teacher, so a scraped catalog row with ``teacher IS NULL`` (the shape
``import_data`` writes when the NTNU page lists no instructor) fell
through to ``update_or_create`` and was silently reassigned to whoever
posted the form. The lookup also keyed on ``code`` alone while the
model's uniqueness is ``(school, code)``.

P13 — both views wrote ``request.POST`` straight into bounded model
fields. SQLite ignores ``CharField.max_length`` and reports a 64-bit
integer range, so dev/test stayed green while production Postgres
raised ``DataError`` / ``IntegrityError`` and threw the teacher's whole
edit away as a raw 500. These tests therefore assert the *validation
layer* rejects the input — never that the database does.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.urls import reverse

from apps.core.models import CourseRecord, TeacherRecord

pytestmark = pytest.mark.django_db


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
        classroom="R101",
        capacity=50,
        office_hours="週一 10:00-12:00",
    )


def _edit_url(course: CourseRecord) -> str:
    return reverse("teacher:edit", kwargs={"course_code": course.code})


def _post_edit(client, course: CourseRecord, **extra):
    """POST the edit form with a valid baseline plus the tested override."""
    data = {
        "code": course.code,
        "name": course.name,
        "category": course.category,
        "classroom": course.classroom,
        "capacity": str(course.capacity),
        "reserved_capacity": "0",
        "external_capacity": "0",
        "credits": str(course.credits),
        "add_rule": "不接受加簽",
        "contact_email": "",
        "office": "",
        "office_hours": course.office_hours,
        "applicable_weeks": "1-18",
        "description": "",
    }
    data.update(extra)
    return client.post(_edit_url(course), data=data)


def _post_create(client, **extra):
    data = {
        "code": "CSIE9001",
        "name": "新課程",
        "english_name": "New Course",
        "credits": "3",
        "category": "elective",
        "classroom": "R201",
        "capacity": "40",
        "reserved_capacity": "0",
        "external_capacity": "0",
        "add_rule": "不接受加簽",
        "contact_email": "new@ntnu.edu.tw",
        "office": "R999",
        "office_hours": "週二 14:00-16:00",
        "applicable_weeks": "1-18",
        "description": "",
    }
    data.update(extra)
    return client.post(reverse("teacher:create"), data=data)


# ---------------------------------------------------------------------------
# P3 — an existing catalog row must never be overwritten by the create form.
# ---------------------------------------------------------------------------


def test_create_course_view_rejects_overwriting_null_teacher_row(client) -> None:
    """A scraped row with ``teacher IS NULL`` must not be claimable.

    ``import_data`` stores ``teacher=None`` for catalog entries with no
    listed instructor. Pre-fix the ownership guard short-circuited to
    False for those rows, so any logged-in teacher could POST the code
    and have ``update_or_create`` reassign the row to themselves.
    """
    orphan = CourseRecord.objects.create(
        code="GE1001",
        name="無教師通識",
        credits=2,
        teacher=None,
        category="ge",
        capacity=120,
    )

    response = _post_create(
        client, code="GE1001", name="我的課", credits="3", category="elective",
    )
    html = response.content.decode()

    assert response.status_code == 200
    assert "此課程代碼已存在於課程目錄中" in html
    # The teacher's input survives the rejected round-trip.
    assert "我的課" in html

    orphan.refresh_from_db()
    assert orphan.teacher_id is None
    assert orphan.name == "無教師通識"
    assert orphan.credits == 2
    assert orphan.category == "ge"
    assert orphan.capacity == 120


def test_create_course_view_rejects_overwriting_own_existing_row(
    client, course_record: CourseRecord,
) -> None:
    """Even the owner must go through the edit page, not the create form.

    Pre-fix the create form silently ran ``update_or_create`` over the
    teacher's own row, wiping every field the create form does not
    render back to its form default.
    """
    response = _post_create(client, code=course_record.code, name="改名")
    html = response.content.decode()

    assert response.status_code == 200
    assert "此課程代碼已是你開設的課程" in html

    course_record.refresh_from_db()
    assert course_record.name == "軟體工程"


def test_create_course_view_keys_existence_check_on_school_and_code(
    client,
) -> None:
    """The uniqueness key is ``(school, code)``, not ``code`` alone.

    A same-code row belonging to another school must neither block the
    create nor be overwritten by it.
    """
    other_school = CourseRecord.objects.create(
        code="X101",
        school="ntou",
        name="他校課程",
        credits=2,
        teacher=None,
        category="elective",
    )

    response = _post_create(client, code="X101", name="本校課程")

    assert response.status_code == 302
    assert CourseRecord.objects.filter(code="X101").count() == 2

    other_school.refresh_from_db()
    assert other_school.name == "他校課程"
    assert other_school.teacher_id is None

    created = CourseRecord.objects.get(code="X101", school="ntnu")
    assert created.name == "本校課程"


# ---------------------------------------------------------------------------
# P13 — bounded fields, choices and required-ness are enforced before write.
# ---------------------------------------------------------------------------


def test_edit_course_view_rejects_over_length_office_hours(
    client, course_record: CourseRecord,
) -> None:
    """``office_hours`` is ``CharField(max_length=128)``.

    SQLite stores the 200-char value happily, so this asserts the form
    layer rejected it — the same input is a ``DataError`` 500 on the
    production Postgres column.
    """
    too_long = "週" * 200

    response = _post_edit(client, course_record, office_hours=too_long)
    html = response.content.decode()

    assert response.status_code == 200
    assert "office_hours" in response.context["form_field_errors"]
    assert "課程資料驗證未通過" in html
    # The summary lists the failing field by its label (the bare label
    # elsewhere on the page carries no colon).
    assert "Office Hours：" in html
    # The rejected value is echoed back so the teacher can trim it.
    assert too_long in html

    course_record.refresh_from_db()
    assert course_record.office_hours == "週一 10:00-12:00"


def test_edit_course_view_rejects_capacity_above_smallint_range(
    client, course_record: CourseRecord,
) -> None:
    """``capacity`` is a ``PositiveSmallIntegerField`` (Postgres smallint).

    SQLite reports a 64-bit range for positive integer columns, so a
    model-derived form field would happily accept 999999 here; the bound
    must be pinned explicitly.
    """
    response = _post_edit(client, course_record, capacity="999999")

    assert response.status_code == 200
    assert "capacity" in response.context["form_field_errors"]

    course_record.refresh_from_db()
    assert course_record.capacity == 50


def test_edit_course_view_rejects_category_outside_model_choices(
    client, course_record: CourseRecord,
) -> None:
    """``category`` accepts only required / elective / ge."""
    response = _post_edit(client, course_record, category="common")

    assert response.status_code == 200
    assert "category" in response.context["form_field_errors"]

    course_record.refresh_from_db()
    assert course_record.category == "elective"


def test_edit_course_view_rejects_empty_course_name(
    client, course_record: CourseRecord,
) -> None:
    """An empty 中文課名 used to save straight through."""
    response = _post_edit(client, course_record, name="")

    assert response.status_code == 200
    assert "name" in response.context["form_field_errors"]

    course_record.refresh_from_db()
    assert course_record.name == "軟體工程"


def test_edit_course_view_rejects_negative_capacity_instead_of_clamping(
    client, course_record: CourseRecord,
) -> None:
    """A negative 修課上限 used to be silently clamped to 0.

    Silent clamping is the same class of defect as silent truncation:
    the teacher was told the save succeeded while the stored number was
    not the one they typed.
    """
    response = _post_edit(client, course_record, capacity="-5")

    assert response.status_code == 200
    assert "capacity" in response.context["form_field_errors"]

    course_record.refresh_from_db()
    assert course_record.capacity == 50


def test_edit_course_view_rejects_non_integer_capacity(
    client, course_record: CourseRecord,
) -> None:
    """Non-numeric input used to keep the stored numbers and only warn
    after the redirect (``?numeric_kept=1``), which read as "saved" —
    it is now a per-field error on the re-rendered form."""
    response = _post_edit(client, course_record, capacity="abc")

    assert response.status_code == 200
    assert "capacity" in response.context["form_field_errors"]

    course_record.refresh_from_db()
    assert course_record.capacity == 50


def test_edit_course_view_rejects_invalid_contact_email(
    client, course_record: CourseRecord,
) -> None:
    response = _post_edit(client, course_record, contact_email="not-an-email")

    assert response.status_code == 200
    assert "contact_email" in response.context["form_field_errors"]

    course_record.refresh_from_db()
    assert course_record.contact_email == ""


def test_create_course_view_rejects_over_length_office(client) -> None:
    """``office`` is ``CharField(max_length=64)``."""
    response = _post_create(client, office="研" * 100)

    assert response.status_code == 200
    assert "office" in response.context["form_field_errors"]
    assert not CourseRecord.objects.filter(code="CSIE9001").exists()


def test_create_course_view_rejects_over_length_code(client) -> None:
    """``code`` is ``CharField(max_length=16)``."""
    response = _post_create(client, code="C" * 40)

    assert response.status_code == 200
    assert "code" in response.context["form_field_errors"]
    assert not CourseRecord.objects.filter(code__startswith="CCCC").exists()


def test_create_course_view_rejects_capacity_above_smallint_range(
    client,
) -> None:
    response = _post_create(client, capacity="999999")

    assert response.status_code == 200
    assert "capacity" in response.context["form_field_errors"]
    assert not CourseRecord.objects.filter(code="CSIE9001").exists()


def test_create_course_view_rejects_category_outside_model_choices(
    client,
) -> None:
    response = _post_create(client, category="common")

    assert response.status_code == 200
    assert "category" in response.context["form_field_errors"]
    assert not CourseRecord.objects.filter(code="CSIE9001").exists()


def test_create_course_view_rejects_empty_course_name(client) -> None:
    response = _post_create(client, name="")

    assert response.status_code == 200
    assert "name" in response.context["form_field_errors"]
    assert not CourseRecord.objects.filter(code="CSIE9001").exists()


def test_edit_template_only_offers_model_category_choices(
    client, course_record: CourseRecord,
) -> None:
    """The 共同科 option posted ``common``, which is not a model choice —
    picking it produced a row no student-facing grouping understands."""
    html = client.get(_edit_url(course_record)).content.decode()

    assert 'value="required"' in html
    assert 'value="elective"' in html
    assert 'value="ge"' in html
    assert 'value="common"' not in html
    assert "共同科" not in html
