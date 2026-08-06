import pytest
from django.contrib.auth.models import User

from apps.core import semester as current_semester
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


def _term(offset: int) -> str:
    """The regular term ``offset`` half-years after the configured one.

    Every expectation below used to be a literal derived from a 114-2
    configuration, so the whole file turned red the morning the term
    rolled to 115-1 even though the code was right. The tabs are defined
    relative to 本學期, so the tests say so too.
    """
    index = current_semester.YEAR * 2 + (current_semester.TERM - 1) + offset
    return f"{index // 2}-{index % 2 + 1}"


def _tab_semesters(grade: int) -> list[str]:
    return [tab["semester"] for tab in _compute_feasibility_tabs(grade)]


# ---------------------------------------------------------------------------
# Tester feedback: a "第三學期" summer suggestion that is not one of the
# four selectable target tabs read as a numeric error. The suggestion must
# snap up to the next OFFERED (term 1/2) tab.
# ---------------------------------------------------------------------------


def test_snap_rounds_summer_term_to_next_offered_tab() -> None:
    # 大二下 student (grade 2): the first tab is at least a year out, so a
    # raw summer term just before it must snap up to that tab.
    tabs = _tab_semesters(grade=2)
    first_year, _ = current_semester.parse_code(tabs[0])
    raw_summer = f"{first_year - 1}-3"

    assert _snap_to_offered_target(raw_summer, grade=2) == tabs[0]


def test_snap_keeps_an_already_offered_semester() -> None:
    tabs = _tab_semesters(grade=2)

    assert _snap_to_offered_target(tabs[1], grade=2) == tabs[1]


def test_snap_never_returns_a_term_3() -> None:
    for raw in ("114-3", "115-3", "116-3", "117-3"):
        snapped = _snap_to_offered_target(raw, grade=2)
        assert snapped is None or not snapped.endswith("-3")


def test_snap_none_passthrough() -> None:
    assert _snap_to_offered_target(None, grade=2) is None


def test_semesters_until_counts_regular_terms() -> None:
    assert _semesters_until(_term(0)) == 0
    assert _semesters_until(_term(2)) == 2
    assert _semesters_until(_term(3)) == 3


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
    # P22: this fixture student holds ONLY a 學程, which no longer sets a
    # 畢業總學分門檻, so the verdict is an honest 尚無法判定 instead of the
    # 不可行 the 6-credit 學程 total used to produce.
    assert "113-1 畢業可行性尚無法判定" in content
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
    # Sophomore: every tab (大三下 onwards) is still in the future — the
    # default is the first of them.
    assert _default_target_semester(grade=2) == _tab_semesters(grade=2)[0]
    # Senior: the tabs before 本學期 have already happened, so whichever
    # tab IS the current term is the first non-past one.
    assert _default_target_semester(grade=4) == current_semester.CODE


def test_build_target_options_marks_active() -> None:
    # Index 1 of the tab set is 大四上 for every configured term.
    target = _tab_semesters(grade=2)[1]

    options = _build_target_options(target_semester=target, grade=2)

    actives = [opt for opt in options if opt["active"]]
    assert len(actives) == 1
    assert actives[0]["semester"] == target
    assert "大四上" in actives[0]["label"]


def test_feasibility_view_uses_grade_driven_default_target(rf) -> None:
    _setup_feasibility_case()
    # No ?target= query string — default should derive from student grade.
    # The fixture creates a grade=3 student, so 大三下 is 本學年 term 2 and
    # is never past; the remaining tabs run into the following two years.
    year = current_semester.YEAR
    request = rf.get("/graduation/feasibility/")
    request.is_mobile = False
    view = FeasibilityView()
    view.setup(request)

    context = view.get_context_data()

    assert context["target_semester"] == f"{year}-2"
    labels = [opt["label"] for opt in context["target_options"]]
    assert any(f"大三下 ({year}-2)" in label for label in labels)
    assert any(f"大四上 ({year + 1}-1)" in label for label in labels)
    assert any(f"大四下 ({year + 1}-2)" in label for label in labels)
    assert any(f"延畢一學期 ({year + 2}-1)" in label for label in labels)
    # The tabs are computed from the live term, never from a hardcoded
    # academic year left behind by an earlier one.
    assert not any(str(year - 1) in label for label in labels)


def test_feasibility_view_anonymous_uses_senior_default_tabs(rf, settings) -> None:
    # No students in DB and DEBUG off → resolve_authenticated_student
    # returns None and the view should still render a sensible tab set.
    settings.DEBUG = False
    request = rf.get("/graduation/feasibility/")
    request.is_mobile = False
    view = FeasibilityView()
    view.setup(request)

    context = view.get_context_data()

    # Anonymous fallback: a grade=4 senior, so the tab span starts one
    # academic year back (大三下) and ends one year forward (延畢一學期).
    year = current_semester.YEAR
    labels = [opt["label"] for opt in context["target_options"]]
    assert any(f"大三下 ({year - 1}-2)" in label for label in labels)
    assert any(f"延畢一學期 ({year + 1}-1)" in label for label in labels)
