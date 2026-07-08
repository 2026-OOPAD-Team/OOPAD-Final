import pytest
from django.contrib.auth.models import User

from apps.core.models import (
    CourseOffering,
    CourseRecord,
    StudentCourseEnrollmentRecord,
    StudentRecord,
    TeacherRecord,
)
from apps.graduation.models import (
    GraduationRequirementRecord,
    RequirementCourseRecord,
    RequirementRuleRecord,
    StudentCreditBucketRecord,
    StudentIdentityRecord,
)
from apps.graduation.views import (
    FeasibilityView,
    _build_target_options,
    _compute_feasibility_tabs,
    _default_target_semester,
    _semesters_until,
    _snap_to_offered_target,
)

pytestmark = pytest.mark.django_db


# ---------------------------------------------------------------------------
# Tester feedback: a "115-3 第三學期" summer suggestion that is not one of
# the four selectable target tabs read as a numeric error. The suggestion
# must snap up to the next OFFERED (term 1/2) tab.
# ---------------------------------------------------------------------------


def test_snap_rounds_summer_term_to_next_offered_tab() -> None:
    # 大二下 student (grade 2): tabs are 115-2 / 116-1 / 116-2 / 117-1.
    # A raw summer 115-3 must snap up to the first offered tab >= it = 116-1.
    assert _snap_to_offered_target("115-3", grade=2) == "116-1"


def test_snap_keeps_an_already_offered_semester() -> None:
    assert _snap_to_offered_target("116-1", grade=2) == "116-1"


def test_snap_never_returns_a_term_3() -> None:
    for raw in ("114-3", "115-3", "116-3", "117-3"):
        snapped = _snap_to_offered_target(raw, grade=2)
        assert snapped is None or not snapped.endswith("-3")


def test_snap_none_passthrough() -> None:
    assert _snap_to_offered_target(None, grade=2) is None


def test_semesters_until_counts_regular_terms() -> None:
    # CURRENT_SEMESTER is 114-2.
    assert _semesters_until("114-2") == 0
    assert _semesters_until("115-2") == 2
    assert _semesters_until("116-1") == 3


def _setup_feasibility_case() -> None:
    teacher = TeacherRecord.objects.create(
        name="林教授",
        email="feasibility@example.edu",
        department="CSIE",
        title="教授",
    )
    completed = CourseRecord.objects.create(
        code="CSIE4010",
        name="機器學習",
        credits=3,
        teacher=teacher,
        category="elective",
        prereq_codes=[],
        timeslots=[],
    )
    missing = CourseRecord.objects.create(
        code="CSIE4070",
        name="人工智慧",
        credits=3,
        teacher=teacher,
        category="elective",
        prereq_codes=[],
        timeslots=[],
    )
    requirement = GraduationRequirementRecord.objects.create(
        identity_type=GraduationRequirementRecord.IdentityType.PROGRAM,
        code="AI",
        name="AI 學程",
        academic_year=113,
        total_required_credits=6,
    )
    rule = RequirementRuleRecord.objects.create(
        requirement=requirement,
        name="AI 必修",
        code_prefix="AI",
        min_credits=6,
    )
    RequirementCourseRecord.objects.create(rule=rule, course=completed, is_required=True)
    RequirementCourseRecord.objects.create(rule=rule, course=missing, is_required=True)
    # F09: feasibility now reads real 開課史 from core.CourseOffering. Seed the
    # missing course as a recent yearly staple (offered in each of the last
    # academic years) so build_offering_semesters projects it forward as a
    # usable offering and the domain flags it 尚未排入 rather than 沒有可用開課
    # 紀錄. A single stale row strictly before the current term would now be
    # (correctly) treated as no-longer-takeable.
    for year in (112, 113, 114):
        CourseOffering.objects.create(
            school="ntnu", year=year, term=1, serial_number=f"AI4070-{year}",
            course_code="CSIE4070", name="人工智慧", credits=3, category="elective",
        )
    student = StudentRecord.objects.create(
        student_id="41143206s",
        name="蔡政翰",
        department="CSIE",
        grade=3,
    )
    StudentIdentityRecord.objects.create(student=student, requirement=requirement)
    StudentCreditBucketRecord.objects.create(student=student, code_prefix="AI", earned_credits=3)
    StudentCourseEnrollmentRecord.objects.create(
        student=student,
        course=completed,
        semester="112-2",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED,
        credits_earned=completed.credits,
    )


def test_feasibility_view_exposes_backend_context(rf) -> None:
    _setup_feasibility_case()
    request = rf.get("/graduation/feasibility/?target=113-1")
    request.is_mobile = False
    view = FeasibilityView()
    view.setup(request)

    context = view.get_context_data()

    assert context["target_semester"] == "113-1"
    assert context["feasibility_summary"]["feasible"] is False
    assert context["feasibility_summary"]["blocker_count"] == 2
    assert context["risks"][0].course_code == "CSIE4070"
    assert context["credit_deficits"] == [{"identity_name": "AI 學程", "deficit": 3}]


def test_apply_plan_url_carries_risk_courses(rf) -> None:
    # 套用建議排課 must deep-link the risk courses into the planner via the
    # ``?slot=<bucket>:<code>`` bootstrap instead of a bare planner link.
    _setup_feasibility_case()
    request = rf.get("/graduation/feasibility/?target=113-1")
    request.is_mobile = False
    view = FeasibilityView()
    view.setup(request)

    context = view.get_context_data()

    assert context["risks"]
    assert "slot=" in context["apply_plan_url"]
    assert "CSIE4070" in context["apply_plan_url"]


def test_apply_plan_url_plain_when_no_risks(rf) -> None:
    # A student with no course requirements has no risks; the button then
    # just navigates to the planner without query params.
    StudentRecord.objects.create(
        student_id="41143207s", name="無風險", department="CSIE", grade=3,
    )
    request = rf.get("/graduation/feasibility/")
    request.is_mobile = False
    view = FeasibilityView()
    view.setup(request)

    context = view.get_context_data()

    assert not context["risks"]
    assert "slot=" not in context["apply_plan_url"]


def test_feasibility_page_renders_backend_data(client) -> None:
    _setup_feasibility_case()
    # Status card + bottom summary panel are now gated on
    # ``request.user.is_authenticated`` so that anonymous / teacher
    # traffic can't see student-facing copy. Force-login the seeded
    # student so the existing assertions on the rendered panels stay
    # meaningful.
    user, _ = User.objects.get_or_create(username="41143206s")
    client.force_login(user)

    response = client.get("/graduation/feasibility/?target=113-1")

    content = response.content.decode()
    assert response.status_code == 200
    assert "113-1 畢業不可行" in content
    assert "人工智慧" in content
    assert "尚未排入目標畢業前的修課計畫" in content


def test_mobile_feasibility_page_renders_backend_data(client) -> None:
    _setup_feasibility_case()
    user, _ = User.objects.get_or_create(username="41143206s")
    client.force_login(user)

    response = client.get(
        "/graduation/feasibility/?target=113-1",
        HTTP_USER_AGENT="Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)",
    )

    content = response.content.decode()
    assert response.status_code == 200
    assert "畢業時程模擬" in content
    assert "人工智慧" in content
    assert "尚缺 3 學分" in content


def test_mobile_feasibility_apply_link_uses_slot_bootstrap(client) -> None:
    """F29b: the mobile 套用此路徑到課表 link must carry the same slot
    bootstrap (apply_plan_url) the desktop page uses, not a bare
    /planner/ link that drops the risk-course slot params."""
    _setup_feasibility_case()
    user, _ = User.objects.get_or_create(username="41143206s")
    client.force_login(user)

    response = client.get(
        "/graduation/feasibility/?target=113-1",
        HTTP_USER_AGENT="Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)",
    )

    content = response.content.decode()
    assert response.status_code == 200
    # The risk course makes apply_plan_url a slot deep-link.
    assert response.context["apply_plan_url"].startswith("/planner/?slot=")
    assert "套用此路徑到課表" in content
    # The rendered mobile button must point at that slot deep-link, not
    # the pre-fix bare "/planner/".
    assert 'href="/planner/?slot=' in content
    assert "CSIE4070" in content


@pytest.mark.parametrize(
    "grade, current_semester, expected",
    [
        # Sophomore (大二下) in 114-2 — the original bug report case.
        (
            2,
            (114, 2),
            [
                ("115-2", "大三下", False, False),
                ("116-1", "大四上", False, False),
                ("116-2", "大四下", False, False),
                ("117-1", "延畢一學期", False, False),
            ],
        ),
        # Junior (大三下) in 114-2 — 大三下 is the current term.
        (
            3,
            (114, 2),
            [
                ("114-2", "大三下", False, True),
                ("115-1", "大四上", False, False),
                ("115-2", "大四下", False, False),
                ("116-1", "延畢一學期", False, False),
            ],
        ),
        # Senior (大四下) in 114-2 — earlier two tabs are in the past.
        (
            4,
            (114, 2),
            [
                ("113-2", "大三下", True, False),
                ("114-1", "大四上", True, False),
                ("114-2", "大四下", False, True),
                ("115-1", "延畢一學期", False, False),
            ],
        ),
        # Freshman (大一下) in 114-2 — every tab is well in the future.
        (
            1,
            (114, 2),
            [
                ("116-2", "大三下", False, False),
                ("117-1", "大四上", False, False),
                ("117-2", "大四下", False, False),
                ("118-1", "延畢一學期", False, False),
            ],
        ),
    ],
)
def test_compute_feasibility_tabs(grade, current_semester, expected) -> None:
    tabs = _compute_feasibility_tabs(grade, current_semester=current_semester)
    actual = [
        (tab["semester"], tab["label_short"], tab["is_past"], tab["is_current"])
        for tab in tabs
    ]
    assert actual == expected


def test_default_target_semester_skips_past_terms() -> None:
    # Sophomore: first tab (大三下 = 115-2) is in the future — pick it.
    assert _default_target_semester(grade=2) == "115-2"
    # Senior in 114-2: 大三下 (113-2) and 大四上 (114-1) are past;
    # default lands on 大四下 = 114-2 (current).
    assert _default_target_semester(grade=4) == "114-2"


def test_build_target_options_marks_active() -> None:
    options = _build_target_options(target_semester="116-1", grade=2)
    actives = [opt for opt in options if opt["active"]]
    assert len(actives) == 1
    assert actives[0]["semester"] == "116-1"
    assert "大四上" in actives[0]["label"]


def test_feasibility_view_uses_grade_driven_default_target(rf) -> None:
    _setup_feasibility_case()
    # No ?target= query string — default should derive from student grade.
    # The fixture creates a grade=3 student; with CURRENT_SEMESTER=(114,2)
    # the first non-past tab is 大三下 = 114-2.
    request = rf.get("/graduation/feasibility/")
    request.is_mobile = False
    view = FeasibilityView()
    view.setup(request)

    context = view.get_context_data()

    assert context["target_semester"] == "114-2"
    labels = [opt["label"] for opt in context["target_options"]]
    # Tabs must be derived from grade=3 + (114,2): 114-2 / 115-1 / 115-2 / 116-1.
    assert any("大三下 (114-2)" in label for label in labels)
    assert any("大四上 (115-1)" in label for label in labels)
    assert any("大四下 (115-2)" in label for label in labels)
    assert any("延畢一學期 (116-1)" in label for label in labels)
    # No stale label from the old hardcoded (112-2, 113-1, 113-2, 114-1).
    assert not any("112-2" in label for label in labels)
    assert not any("113-2" in label for label in labels)


def test_feasibility_view_anonymous_uses_senior_default_tabs(rf, settings) -> None:
    # No students in DB and DEBUG off → resolve_authenticated_student
    # returns None and the view should still render a sensible tab set.
    settings.DEBUG = False
    request = rf.get("/graduation/feasibility/")
    request.is_mobile = False
    view = FeasibilityView()
    view.setup(request)

    context = view.get_context_data()

    # Anonymous fallback: grade=4 senior in 114-2 → tabs span 113-2..115-1.
    labels = [opt["label"] for opt in context["target_options"]]
    assert any("大三下 (113-2)" in label for label in labels)
    assert any("延畢一學期 (115-1)" in label for label in labels)
