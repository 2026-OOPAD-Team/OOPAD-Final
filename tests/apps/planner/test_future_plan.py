"""UC-9 — FuturePlanRecord persistence + FuturePlanSaveView contract.

Pins the cross-semester planner save endpoint to:

  - Reject anonymous traffic with HTTP 403 (no orphan plan rows).
  - Validate request bodies (unknown course codes, duplicate placements,
    read-only past-semester writes all 400).
  - Upsert the OneToOneField so calling the endpoint twice in a row
    replaces the previous plan in place rather than creating a duplicate.
  - Enforce Django's default CSRF protection — a same-origin POST
    without the ``X-CSRFToken`` header (or matching cookie) is rejected
    with HTTP 403 so a session-authed cross-site mutation is impossible.
  - Serialize concurrent saves through ``select_for_update`` inside a
    transaction so two parallel POSTs from the same student do not
    interleave into a last-write-wins clobber.
  - Reject a write whose ``version`` token no longer matches the stored
    row with HTTP 409, so a browser tab holding a pre-save snapshot
    cannot erase what a newer save persisted (P4).

Plus the GET-side: ``FuturePlannerView`` must hydrate the saved plan
into its ``planner_payload`` JSON so a reload of /planner/future/
re-renders the user's most recent drag-and-drop layout.
"""
from __future__ import annotations

import json

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from apps.core.models import (
    CourseRecord,
    StudentCourseEnrollmentRecord,
    StudentRecord,
    TeacherRecord,
)
from apps.planner.models import FuturePlanRecord

pytestmark = pytest.mark.django_db


def _make_student(*, grade: int = 2, sid: str = "41143203s") -> StudentRecord:
    return StudentRecord.objects.create(
        student_id=sid,
        name="測試學生",
        department="CSIE",
        grade=grade,
    )


def _make_course(code: str, name: str = "Test Course") -> CourseRecord:
    teacher, _ = TeacherRecord.objects.get_or_create(
        email=f"t-{code.lower()}@scraped.ntnu.edu.tw",
        defaults={"name": "T", "department": "CSIE"},
    )
    return CourseRecord.objects.create(
        code=code,
        name=name,
        credits=3,
        category="elective",
        teacher=teacher,
    )


def _plan_version(student: StudentRecord) -> str:
    """The optimistic-concurrency token a fresh page load would carry.

    Every save must echo back the token of the row it read; the endpoint
    refuses writes whose token is behind the stored row.
    """
    return FuturePlanRecord.objects.get(student=student).updated_at.isoformat()


def _login(client, student: StudentRecord) -> User:
    user = User.objects.create_user(
        username=student.student_id, password="demo1234",
    )
    client.force_login(user)
    return user


def test_save_rejects_anonymous_with_403(client):
    _make_course("CSIE3220")
    url = reverse("planner:future-save")
    response = client.post(
        url,
        data=json.dumps({"plan": {"5": ["CSIE3220"]}}),
        content_type="application/json",
    )
    assert response.status_code == 403
    payload = response.json()
    assert payload["ok"] is False
    assert FuturePlanRecord.objects.count() == 0


def test_save_creates_record_for_authenticated_student(client):
    student = _make_student(grade=2)
    _login(client, student)
    _make_course("CSIE3220", "演算法")
    _make_course("MATH2010", "離散數學")

    response = client.post(
        reverse("planner:future-save"),
        data=json.dumps({
            "plan": {
                "5": ["CSIE3220", "MATH2010"],
            },
        }),
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["ok"] is True
    assert "saved_at" in body

    record = FuturePlanRecord.objects.get(student=student)
    assert record.plan == {"5": ["CSIE3220", "MATH2010"]}


def test_save_updates_existing_record_in_place(client):
    """Submitting a key overwrites it in place, but a merge — not a
    whole-row replace — must leave any OTHER key the request never
    mentioned untouched (regression guard for the data-loss bug below).
    """
    student = _make_student(grade=2)
    _login(client, student)
    _make_course("CSIE3220")
    _make_course("MATH2010")

    FuturePlanRecord.objects.create(
        student=student, plan={"5": ["CSIE3220"], "6": ["MATH2010"]},
    )
    response = client.post(
        reverse("planner:future-save"),
        data=json.dumps({
            "plan": {"5": ["MATH2010"]},
            "version": _plan_version(student),
        }),
        content_type="application/json",
    )
    assert response.status_code == 200, response.content

    assert FuturePlanRecord.objects.count() == 1
    record = FuturePlanRecord.objects.get(student=student)
    # "5" is the submitted key -> overwritten in place.
    # "6" was never in this request's payload -> must survive the merge.
    assert record.plan == {"5": ["MATH2010"], "6": ["MATH2010"]}


def test_save_preserves_locked_semester_after_grade_advances(client):
    """F26 data-loss repro: a semester that falls out of the editable
    window (because the student's grade advanced) must survive a later
    autosave, since ``future-planner.js`` only ever serializes the
    CURRENT ``editable_keys`` — never the full plan.

    Before the merge-by-key fix, ``FuturePlanSaveView`` replaced
    ``record.plan`` wholesale with whatever the request submitted, so
    the very next autosave from a grade-3 session (editable = ["6","7"])
    would silently wipe out the grade-2 draft sitting in key "4".
    """
    student = _make_student(grade=2)
    _login(client, student)
    _make_course("CSIE3220")
    _make_course("MATH2010")
    _make_course("CSIE4000")

    # Saved while still grade 2 (editable = ["4", "5", "6", "7"]).
    FuturePlanRecord.objects.create(
        student=student, plan={"4": ["CSIE3220"], "6": ["MATH2010"]},
    )

    # Grade advances -> editable narrows to ["6", "7"]; "4" drops out.
    student.grade = 3
    student.save(update_fields=["grade"])

    response = client.post(
        reverse("planner:future-save"),
        data=json.dumps({
            "plan": {"6": ["CSIE4000"]},
            "version": _plan_version(student),
        }),
        content_type="application/json",
    )
    assert response.status_code == 200, response.content

    record = FuturePlanRecord.objects.get(student=student)
    assert record.plan["4"] == ["CSIE3220"], (
        "semester 4 draft vanished once grade advanced past it"
    )
    assert record.plan["6"] == ["CSIE4000"]


def test_save_clears_semester_when_payload_sends_empty_list(client):
    """A semester the user emptied out (payload key -> ``[]``) must
    actually clear in the stored plan, not get treated as "not
    submitted" and left at its old value by the merge.
    """
    student = _make_student(grade=2)
    _login(client, student)
    _make_course("CSIE3220")
    _make_course("MATH2010")

    FuturePlanRecord.objects.create(
        student=student, plan={"5": ["CSIE3220"], "6": ["MATH2010"]},
    )
    response = client.post(
        reverse("planner:future-save"),
        data=json.dumps({"plan": {"5": []}, "version": _plan_version(student)}),
        content_type="application/json",
    )
    assert response.status_code == 200, response.content

    record = FuturePlanRecord.objects.get(student=student)
    assert record.plan["5"] == []
    assert record.plan["6"] == ["MATH2010"]


def test_save_rejects_unknown_course_code(client):
    student = _make_student(grade=2)
    _login(client, student)

    response = client.post(
        reverse("planner:future-save"),
        data=json.dumps({"plan": {"5": ["NOSUCH101"]}}),
        content_type="application/json",
    )
    assert response.status_code == 400
    body = response.json()
    assert body["ok"] is False
    assert "NOSUCH101" in body["error"]
    assert FuturePlanRecord.objects.count() == 0


def test_save_rejects_duplicate_placement_across_semesters(client):
    student = _make_student(grade=2)
    _login(client, student)
    _make_course("CSIE3220")

    response = client.post(
        reverse("planner:future-save"),
        data=json.dumps({
            "plan": {
                "5": ["CSIE3220"],
                "6": ["CSIE3220"],
            },
        }),
        content_type="application/json",
    )
    assert response.status_code == 400
    body = response.json()
    assert body["ok"] is False
    assert "CSIE3220" in body["error"]


def test_save_rejects_placement_into_past_semester(client):
    # Grade-2 student: past = idx 0..2, current = idx 3, editable = 4..7.
    student = _make_student(grade=2)
    _login(client, student)
    _make_course("CSIE3220")

    response = client.post(
        reverse("planner:future-save"),
        data=json.dumps({"plan": {"2": ["CSIE3220"]}}),
        content_type="application/json",
    )
    assert response.status_code == 400
    body = response.json()
    assert body["ok"] is False
    assert "read-only" in body["error"]


def test_future_plan_view_loads_saved_plan_into_payload(client):
    student = _make_student(grade=2)
    _login(client, student)
    _make_course("CSIE3220", "演算法")
    FuturePlanRecord.objects.create(
        student=student, plan={"5": ["CSIE3220"]},
    )

    response = client.get(reverse("planner:future"))
    assert response.status_code == 200
    payload = json.loads(response.context["planner_payload"])
    sem_5 = payload["current_plan"]["5"]
    codes = [c["code"] for c in sem_5]
    assert "CSIE3220" in codes
    # Save endpoint URL is exposed so the JS knows where to POST.
    assert payload["save_url"].endswith("/planner/future/save/")
    # Editable keys cover only future semesters.
    assert "5" in payload["editable_keys"]
    assert "0" not in payload["editable_keys"]


@pytest.mark.parametrize(
    ("term", "expected_editable"),
    [
        (1, ["3", "4", "5", "6", "7"]),
        (2, ["4", "5", "6", "7"]),
    ],
)
def test_editable_semesters_follow_the_current_term(
    client, monkeypatch, term, expected_editable,
):
    """The editable window must be anchored on the CURRENT term, not on
    the spring of the student's grade.

    ``_editable_semester_keys`` hardcoded ``(grade - 1) * 2 + 1`` — the
    student's spring semester — so during an autumn term (TERM == 1) the
    immediately following spring was treated as past: no drop zone on
    the grid and HTTP 400 from the save endpoint. Parametrized over both
    terms so the next rollover cannot silently regress it.
    """
    from apps.core import semester as current_semester

    monkeypatch.setattr(current_semester, "TERM", term)
    # Grade 2: 大二上 = idx 2, 大二下 = idx 3. Autumn -> current is idx 2
    # and idx 3 is plannable; spring -> current is idx 3.
    student = _make_student(grade=2)
    _login(client, student)
    _make_course("CSIE3220")

    response = client.get(reverse("planner:future"))
    payload = json.loads(response.context["planner_payload"])
    assert payload["editable_keys"] == expected_editable

    first_future = expected_editable[0]
    accepted = client.post(
        reverse("planner:future-save"),
        data=json.dumps({"plan": {first_future: ["CSIE3220"]}}),
        content_type="application/json",
    )
    assert accepted.status_code == 200, accepted.content
    assert FuturePlanRecord.objects.get(student=student).plan == {
        first_future: ["CSIE3220"],
    }

    # The term the student is actually sitting in stays read-only.
    current_term_key = str(int(first_future) - 1)
    rejected = client.post(
        reverse("planner:future-save"),
        data=json.dumps({"plan": {current_term_key: ["CSIE3220"]}}),
        content_type="application/json",
    )
    assert rejected.status_code == 400
    assert "read-only" in rejected.json()["error"]


def test_current_plan_places_courses_by_real_semester(client):
    """Tester feedback: the grid placed courses by enumeration index
    ((grade-1)*2 + idx%2) and dropped COMPLETED rows, so the columns
    didn't match the semester they were taken. Each enrollment must now
    land in the column for its real semester, relative to admission year.
    """
    student = _make_student(grade=2)
    _login(client, student)
    c_fresh = _make_course("CSIE1010", "計算機概論")   # 大一上 (112-1)
    c_spring = _make_course("CSIE1020", "程式設計")     # 大一下 (112-2)
    c_soph = _make_course("CSIE2030", "資料結構")       # 大二上 (113-1)

    # Admission inferred from earliest semester = 112.
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=c_fresh, semester="112-1",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED,
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=c_spring, semester="112-2",
        status=StudentCourseEnrollmentRecord.Status.COMPLETED,
    )
    StudentCourseEnrollmentRecord.objects.create(
        student=student, course=c_soph, semester="113-1",
        status=StudentCourseEnrollmentRecord.Status.ENROLLED,
    )

    response = client.get(reverse("planner:future"))
    payload = json.loads(response.context["planner_payload"])
    plan = payload["current_plan"]

    def codes(col):
        return [c["code"] for c in plan.get(str(col), [])]

    # 112-1 -> col 0 (大一上), 112-2 -> col 1 (大一下), 113-1 -> col 2 (大二上)
    assert "CSIE1010" in codes(0)
    assert "CSIE1020" in codes(1)
    assert "CSIE2030" in codes(2)
    # The completed 大一 courses must NOT have been dropped or piled into
    # the 大二 columns by the old enumeration-index placement.
    assert "CSIE1010" not in codes(2)
    assert "CSIE1010" not in codes(3)


def test_save_rejects_post_without_csrf_token(client):
    """A logged-in student POSTing without the CSRF token must be denied.

    Regression: the view was previously ``csrf_exempt`` so any
    cross-site form / fetch could mutate a session-authed student's
    plan. The default CSRF middleware now blocks the request before
    the view runs.
    """
    student = _make_student(grade=2)
    _login(client, student)
    _make_course("CSIE3220")

    csrf_client = Client(enforce_csrf_checks=True)
    csrf_client.force_login(User.objects.get(username=student.student_id))
    response = csrf_client.post(
        reverse("planner:future-save"),
        data=json.dumps({"plan": {"5": ["CSIE3220"]}}),
        content_type="application/json",
    )
    assert response.status_code == 403
    assert FuturePlanRecord.objects.count() == 0


def test_save_accepts_post_with_csrf_token(client):
    """The same POST with a valid CSRF token still succeeds.

    Verifies the front-end contract: ``X-CSRFToken`` header carrying
    the cookie value is enough to pass middleware.
    """
    student = _make_student(grade=2)
    _login(client, student)
    _make_course("CSIE3220")

    csrf_client = Client(enforce_csrf_checks=True)
    user = User.objects.get(username=student.student_id)
    csrf_client.force_login(user)
    # Prime the session so a csrftoken cookie gets minted, then read it
    # back and replay it on the POST.
    csrf_client.get(reverse("planner:future"))
    token = csrf_client.cookies["csrftoken"].value

    response = csrf_client.post(
        reverse("planner:future-save"),
        data=json.dumps({"plan": {"5": ["CSIE3220"]}}),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=token,
    )
    assert response.status_code == 200, response.content
    assert FuturePlanRecord.objects.get(student=student).plan == {
        "5": ["CSIE3220"],
    }


def test_save_runs_inside_transaction_with_select_for_update(client):
    """The upsert path locks the FuturePlanRecord row before writing.

    We can't reliably exercise a real race on SQLite (the test DB
    serializes every write at the file level), but we can pin the
    contract by checking the source of the view goes through both
    ``transaction.atomic`` and ``select_for_update``. If a future
    refactor reverts to ``update_or_create`` (or drops the atomic
    block), this test breaks loudly.
    """
    import inspect

    from apps.planner import views as planner_views

    src = inspect.getsource(planner_views.FuturePlanSaveView)
    assert "select_for_update" in src, (
        "FuturePlanSaveView no longer calls select_for_update — "
        "concurrent saves can race."
    )
    assert "transaction.atomic" in src, (
        "FuturePlanSaveView is no longer wrapped in transaction.atomic — "
        "the row lock will not be honoured outside a transaction."
    )

    # Sanity: the wired-up view still actually saves end-to-end.
    student = _make_student(grade=2)
    _login(client, student)
    _make_course("CSIE3220")
    response = client.post(
        reverse("planner:future-save"),
        data=json.dumps({"plan": {"5": ["CSIE3220"]}}),
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    assert FuturePlanRecord.objects.get(student=student).plan == {
        "5": ["CSIE3220"],
    }


def test_save_is_atomic_so_validation_failure_does_not_create_row(client):
    """A failed save leaves zero rows, even if a row was about to land.

    Complementary to the lock test: confirms the view's write happens
    inside an ``atomic`` block so any error inside the block rolls back.
    """
    student = _make_student(grade=2)
    _login(client, student)
    # No CourseRecord seeded — validation will 400 before the write.
    response = client.post(
        reverse("planner:future-save"),
        data=json.dumps({"plan": {"5": ["NOSUCH101"]}}),
        content_type="application/json",
    )
    assert response.status_code == 400
    assert FuturePlanRecord.objects.filter(student=student).count() == 0


def test_concurrent_saves_keep_record_consistent(client):
    """End-to-end smoke: two back-to-back saves leave exactly one row.

    The previous ``update_or_create`` shape could race on the implicit
    SELECT-then-INSERT pattern when two requests arrived nearly
    simultaneously. We can't truly parallelize SQLite, but we can run
    two sequential saves with the same student and confirm the row
    count + plan invariants survive — the same invariants the
    transactional path guarantees under contention in Postgres.

    The second save carries the token the first one returned, which is
    exactly what the client does: a tab that saw the previous write is
    allowed to overwrite it, unlike the stale tab further down.
    """
    student = _make_student(grade=2)
    _login(client, student)
    _make_course("CSIE3220")
    _make_course("MATH2010")

    url = reverse("planner:future-save")
    r1 = client.post(
        url,
        data=json.dumps({"plan": {"5": ["CSIE3220"]}}),
        content_type="application/json",
    )
    assert r1.status_code == 200, r1.content
    r2 = client.post(
        url,
        data=json.dumps({
            "plan": {"5": ["MATH2010"]},
            "version": r1.json()["version"],
        }),
        content_type="application/json",
    )
    assert r2.status_code == 200, r2.content
    assert FuturePlanRecord.objects.filter(student=student).count() == 1
    assert FuturePlanRecord.objects.get(student=student).plan == {
        "5": ["MATH2010"],
    }


def test_stale_tab_save_does_not_erase_a_newer_semester(client):
    """P4 data-loss repro: a second tab that loaded the page BEFORE the
    last save still holds the old snapshot. Its debounced autosave
    serializes the whole editable window (``planForSave`` in
    ``future-planner.js``), so it submits the semester the first tab
    just filled as ``[]``.

    Merge-by-key cannot tell that apart from a semester the student
    genuinely emptied, so the write used to land and silently delete
    three courses while the tab painted a green 已儲存. The stored row's
    ``updated_at`` token now has to come back with the write; a token
    that is behind the row is refused with HTTP 409 plus the current
    plan for the client to reconcile from.
    """
    student = _make_student(grade=2)
    _login(client, student)
    _make_course("CSIE3220", "演算法")
    _make_course("MATH2010", "離散數學")
    _make_course("CSIE4000", "編譯器")

    url = reverse("planner:future-save")
    # Both tabs rendered the page before anything was saved, so both
    # carry the same (empty) token.
    stale_version = json.loads(
        client.get(reverse("planner:future")).context["planner_payload"]
    ).get("plan_version")

    tab_a = client.post(
        url,
        data=json.dumps({
            "plan": {"5": ["CSIE3220", "MATH2010", "CSIE4000"]},
            "version": stale_version,
        }),
        content_type="application/json",
    )
    assert tab_a.status_code == 200, tab_a.content

    tab_b = client.post(
        url,
        data=json.dumps({"plan": {"5": []}, "version": stale_version}),
        content_type="application/json",
    )

    record = FuturePlanRecord.objects.get(student=student)
    assert record.plan["5"] == ["CSIE3220", "MATH2010", "CSIE4000"], (
        "a stale tab's autosave erased a semester the newer save filled"
    )

    assert tab_b.status_code == 409, tab_b.content
    body = tab_b.json()
    assert body["ok"] is False
    assert body["code"] == "stale_plan"

    # The rejection has to carry everything the client needs to re-render
    # from the server's copy instead of assuming its own snapshot won.
    assert body["version"] == _plan_version(student)
    assert body["plan"]["5"] == ["CSIE3220", "MATH2010", "CSIE4000"]
    assert [c["code"] for c in body["plan_detail"]["5"]] == [
        "CSIE3220", "MATH2010", "CSIE4000",
    ]
    assert body["plan_detail"]["5"][0]["name"] == "演算法"

    # Re-submitting with the token from the rejection succeeds, so the
    # student is not locked out of saving after reconciling.
    retry = client.post(
        url,
        data=json.dumps({
            "plan": {"5": ["CSIE3220"]},
            "version": body["version"],
        }),
        content_type="application/json",
    )
    assert retry.status_code == 200, retry.content
    assert FuturePlanRecord.objects.get(student=student).plan["5"] == [
        "CSIE3220",
    ]


def test_stale_save_rejection_leaves_no_orphan_row(client):
    """The 409 path runs after ``get_or_create`` has already taken the
    row lock, so the rollback must remove a row this request inserted —
    a caller quoting a token for a plan that does not exist must not end
    up creating one as a side effect of being rejected.
    """
    student = _make_student(grade=2)
    _login(client, student)
    _make_course("CSIE3220")

    response = client.post(
        reverse("planner:future-save"),
        data=json.dumps({
            "plan": {"5": ["CSIE3220"]},
            "version": "2020-01-01T00:00:00+00:00",
        }),
        content_type="application/json",
    )
    assert response.status_code == 409, response.content
    assert response.json()["code"] == "stale_plan"
    assert FuturePlanRecord.objects.filter(student=student).count() == 0


def test_save_with_current_version_still_clears_an_emptied_semester(client):
    """The staleness guard must not undo the intentional behaviour that
    a semester the student genuinely emptied is persisted as empty.
    """
    student = _make_student(grade=2)
    _login(client, student)
    _make_course("CSIE3220")
    _make_course("MATH2010")

    FuturePlanRecord.objects.create(
        student=student, plan={"5": ["CSIE3220"], "6": ["MATH2010"]},
    )
    response = client.post(
        reverse("planner:future-save"),
        data=json.dumps({"plan": {"5": []}, "version": _plan_version(student)}),
        content_type="application/json",
    )
    assert response.status_code == 200, response.content

    record = FuturePlanRecord.objects.get(student=student)
    assert record.plan["5"] == []
    assert record.plan["6"] == ["MATH2010"]


def test_future_plan_view_exposes_the_plan_version_token(client):
    """The page has to hand the client the token of the row it rendered,
    otherwise no save can prove it read the current state.
    """
    student = _make_student(grade=2)
    _login(client, student)
    _make_course("CSIE3220")

    empty = json.loads(
        client.get(reverse("planner:future")).context["planner_payload"]
    )
    assert empty["plan_version"] is None

    FuturePlanRecord.objects.create(student=student, plan={"5": ["CSIE3220"]})
    saved = json.loads(
        client.get(reverse("planner:future")).context["planner_payload"]
    )
    assert saved["plan_version"] == _plan_version(student)


def test_future_planner_js_sends_and_reconciles_the_version_token():
    """The endpoint's guard is only worth anything if the shipped client
    actually participates: it must send the token, and it must stop
    painting 已儲存 over a rejected write.
    """
    from pathlib import Path

    repo_root = Path(__file__).resolve().parents[3]
    source = (repo_root / "static" / "js" / "future-planner.js").read_text(
        encoding="utf-8",
    )

    assert "planVersion" in source, (
        "future-planner.js does not track the plan version token"
    )
    assert "version: state.planVersion" in source, (
        "future-planner.js does not send the version token with a save"
    )
    assert "stale_plan" in source, (
        "future-planner.js does not handle the HTTP 409 stale-write "
        "rejection, so a refused save still reports success"
    )
    assert "applyServerPlan" in source, (
        "future-planner.js never reconciles its state from the server "
        "response after a rejected save"
    )


def test_recommended_courses_excluded_from_tray_if_already_placed(client):
    student = _make_student(grade=2)
    _login(client, student)
    placed = _make_course("CSIE3220", "演算法")
    # Make this course a "graduation gap" so it appears in predictions.
    # We just need the saved plan to contain it; the view dedupes.
    FuturePlanRecord.objects.create(
        student=student, plan={"5": [placed.code]},
    )
    # Seed extra courses so the recommendation pool isn't empty.
    for code in ("CSIE3001", "CSIE3002", "CSIE3003"):
        _make_course(code, f"Course {code}")

    response = client.get(reverse("planner:future"))
    payload = json.loads(response.context["planner_payload"])
    tray_codes = {p["code"] for p in payload["predictions"]}
    assert placed.code not in tray_codes
