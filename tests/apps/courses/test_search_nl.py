"""UC-2 NL search wire-up regression tests.

Pins the contract introduced by the "wire NL predicates into ORM
filter" fix: each predicate the rule parser now extracts must
actually narrow the result list, instead of being silently dropped
on the floor.

Scenarios covered:

* Free-day negation — "週三沒課的XXX" excludes courses meeting on
  Wednesday rather than including them.
* Period-start — "週一第一節" keeps only courses with a slot at
  period 1 on Monday.
* Credits + min rating — "3學分且評價4以上" applies both filters,
  not just one.
* Subject keyword alias — "線代" resolves to "線性代數" name match.
* Instructor name — "林軒田 老師" picks up by teacher name.
* The two prod sample queries reduce the catalog to a manageable
  count (the bug was returning 2500+ rows; we assert << 50).
"""
from __future__ import annotations

import pytest
from django.test import Client

from apps.core.models import (
    CourseRecord,
    TeacherRecord,
)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _force_rule_parser(monkeypatch):
    """Force the rule-only parser so tests never hit the LLM.

    The view reads ``DJANGO_NL_PROVIDER`` at request time; pinning it
    to ``rules`` keeps every assertion deterministic.
    """
    monkeypatch.setenv("DJANGO_NL_PROVIDER", "rules")
    # Make sure the legacy KeyBERT path stays disabled.
    monkeypatch.delenv("DJANGO_ENABLE_ML_SEARCH", raising=False)
    yield


@pytest.fixture
def teacher() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="林軒田",
        email="lin-nl-test@ntnu.edu.tw",
        department="CSIE",
        title="教授",
    )


@pytest.fixture
def teacher_other() -> TeacherRecord:
    return TeacherRecord.objects.create(
        name="陳老師",
        email="chen-nl-test@ntnu.edu.tw",
        department="MATH",
        title="副教授",
    )


def _make_course(
    teacher_rec: TeacherRecord,
    code: str,
    name: str,
    *,
    timeslots: list[dict],
    credits: int = 3,
) -> CourseRecord:
    return CourseRecord.objects.create(
        code=code,
        name=name,
        credits=credits,
        teacher=teacher_rec,
        category="elective",
        timeslots=timeslots,
    )


# ---------------------------------------------------------------------------
# free_days — the headline bug from the prod audit
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# F27 / F29a — NL result cards get the 加入候選 action like search cards
# ---------------------------------------------------------------------------


def test_nl_result_card_has_candidate_add_button_and_form(
    teacher: TeacherRecord,
) -> None:
    """The NL result card must reuse the search card's 加入候選 wiring:
    an out-of-line POST form to the shared candidate-add endpoint, and a
    button targeting it via the HTML5 form="" attribute."""
    _make_course(
        teacher, "CSU2001", "計算機概論",
        timeslots=[{"day": 1, "period": 2}],
    )
    content = Client().get("/search/nl/").content.decode()
    assert 'action="/planner/candidates/add/"' in content
    assert 'name="course_code" value="CSU2001"' in content
    assert "加入候選" in content
    assert 'form="candidate-add-CSU2001"' in content
    assert 'id="candidate-add-CSU2001"' in content
    assert 'name="next"' in content


def test_nl_page_renders_candidate_banner(teacher: TeacherRecord) -> None:
    """After the candidate-add redirect lands back with ?candidate_added=,
    the NL page shows the same success banner the search page shows."""
    _make_course(
        teacher, "CSU2001", "計算機概論",
        timeslots=[{"day": 1, "period": 2}],
    )
    content = Client().get(
        "/search/nl/", {"candidate_added": "CSU2001"},
    ).content.decode()
    assert "已將 CSU2001 加入候選池" in content
    content = Client().get(
        "/search/nl/", {"candidate_error": "未知課程代碼: NOSUCH"},
    ).content.decode()
    assert "未知課程代碼: NOSUCH" in content


def test_free_day_excludes_courses_on_that_day(
    teacher: TeacherRecord,
) -> None:
    """週三沒課 should drop every course meeting on Wednesday."""
    _make_course(
        teacher, "L01", "線性代數一",
        timeslots=[{"day": 1, "period": 3}],
    )
    _make_course(
        teacher, "L02", "線性代數二",
        timeslots=[{"day": 3, "period": 4}],
    )
    _make_course(
        teacher, "L03", "線性代數三",
        timeslots=[{"day": 4, "period": 5}],
    )
    response = Client().get("/search/nl/?q=週三沒課的線代")
    codes = {c.code for c in response.context["results"]}
    # L02 meets on Wed; should be excluded. L01 / L03 remain.
    assert codes == {"L01", "L03"}


def test_free_day_with_subject_alias_compounds(
    teacher: TeacherRecord, teacher_other: TeacherRecord,
) -> None:
    """The subject alias narrows the catalog before free_day applies."""
    _make_course(
        teacher, "L10", "線性代數一",
        timeslots=[{"day": 1, "period": 3}],
    )
    _make_course(
        teacher_other, "M10", "微積分一",
        timeslots=[{"day": 1, "period": 3}],
    )
    response = Client().get("/search/nl/?q=週三沒課的線代")
    codes = {c.code for c in response.context["results"]}
    # M10 is microcalc, not linear algebra — filtered out by
    # subject_keywords. L10 is on Mon, not Wed — survives.
    assert codes == {"L10"}


# ---------------------------------------------------------------------------
# period_start + days + credits + rating_min — the four-predicate query
# ---------------------------------------------------------------------------


def test_period_start_filter_keeps_only_matching_period(
    teacher: TeacherRecord,
) -> None:
    """週一第一節 must drop courses without a slot at period 1 on Mon."""
    _make_course(
        teacher, "P1", "Period One",
        timeslots=[{"day": 1, "period": 1}],
    )
    _make_course(
        teacher, "P2", "Period Three Mon",
        timeslots=[{"day": 1, "period": 3}],
    )
    _make_course(
        teacher, "P3", "Period One Tue",
        timeslots=[{"day": 2, "period": 1}],
    )
    response = Client().get("/search/nl/?q=週一第一節的課")
    codes = {c.code for c in response.context["results"]}
    # Only P1 has both day=1 and period=1.
    assert codes == {"P1"}


def test_compound_query_credit_plus_period_plus_rating(
    teacher: TeacherRecord,
) -> None:
    """週一第一節3學分且評價4以上的課 narrows to the matching row."""
    _make_course(
        teacher, "C1", "Match", credits=3,
        timeslots=[{"day": 1, "period": 1}],
    )
    # Wrong period.
    _make_course(
        teacher, "C2", "Skip-period", credits=3,
        timeslots=[{"day": 1, "period": 3}],
    )
    # Wrong credit count.
    _make_course(
        teacher, "C3", "Skip-credits", credits=2,
        timeslots=[{"day": 1, "period": 1}],
    )
    # Wrong day.
    _make_course(
        teacher, "C4", "Skip-day", credits=3,
        timeslots=[{"day": 2, "period": 1}],
    )
    response = Client().get(
        "/search/nl/?q=週一第一節3學分且評價4以上的課",
    )
    codes = {c.code for c in response.context["results"]}
    # MinRatingFilter is inclusive on unrated courses, so all
    # 4 candidates would pass the rating step; the discriminating
    # filters are day + period_start + credits.
    assert codes == {"C1"}


# ---------------------------------------------------------------------------
# Instructor + subject alias
# ---------------------------------------------------------------------------


def test_instructor_filter_matches_teacher_name(
    teacher: TeacherRecord, teacher_other: TeacherRecord,
) -> None:
    """林軒田老師 keeps only courses whose teacher.name contains 林軒田."""
    _make_course(
        teacher, "I1", "Course by Lin",
        timeslots=[{"day": 1, "period": 3}],
    )
    _make_course(
        teacher_other, "I2", "Course by Chen",
        timeslots=[{"day": 1, "period": 3}],
    )
    response = Client().get("/search/nl/?q=林軒田老師的課")
    codes = {c.code for c in response.context["results"]}
    assert codes == {"I1"}


def test_subject_alias_xian_dai_matches_full_name(
    teacher: TeacherRecord,
) -> None:
    """線代 maps to 線性代數 substring match on course name."""
    _make_course(
        teacher, "S1", "線性代數一",
        timeslots=[{"day": 1, "period": 3}],
    )
    _make_course(
        teacher, "S2", "微積分一",
        timeslots=[{"day": 1, "period": 3}],
    )
    _make_course(
        teacher, "S3", "資料結構",
        timeslots=[{"day": 1, "period": 3}],
    )
    response = Client().get("/search/nl/?q=線代")
    codes = {c.code for c in response.context["results"]}
    assert codes == {"S1"}


# ---------------------------------------------------------------------------
# Bug regression: result count must be bounded
# ---------------------------------------------------------------------------


def test_prod_bug_result_count_bounded(teacher: TeacherRecord) -> None:
    """When the user constrains the query, the result count must shrink.

    Reproduces the prod regression where "週三沒課的線代" returned
    2568 rows. With the fix in place a 50-course catalog with only
    one matching course must drop to that single row, not all 50.
    """
    # 49 noise courses on Wednesday — all should be excluded by
    # the free_day=3 filter.
    for i in range(49):
        _make_course(
            teacher, f"N{i:02d}", f"Other {i}",
            timeslots=[{"day": 3, "period": 3}],
        )
    # One real "線代" course on a different day.
    _make_course(
        teacher, "LA1", "線性代數一",
        timeslots=[{"day": 1, "period": 3}],
    )
    response = Client().get("/search/nl/?q=週三沒課的線代")
    count = response.context["total_count"]
    # Pre-fix: 50 (filter dropped on the floor). Post-fix: 1.
    assert count == 1


def test_empty_query_returns_all(teacher: TeacherRecord) -> None:
    """Empty ``?q=`` must not 500 and must show the whole catalog."""
    _make_course(
        teacher, "E1", "Echo", timeslots=[{"day": 1, "period": 3}],
    )
    response = Client().get("/search/nl/?q=")
    assert response.status_code == 200
    assert response.context["total_count"] == 1


def test_unparseable_query_shows_honest_notice(teacher: TeacherRecord) -> None:
    """A query the parser can't turn into ANY condition (no structured
    filter, no surviving keyword) returns the whole catalog — the page
    must say so instead of pretending a keyword search ran."""
    _make_course(
        teacher, "U1", "Uniq", timeslots=[{"day": 1, "period": 3}],
    )
    response = Client().get("/search/nl/?q=我想找好課")
    content = response.content.decode()
    assert response.status_code == 200
    assert response.context["total_count"] == 1
    assert "無法從" in content
    assert "全詞庫關鍵字搜尋" not in content


# ---------------------------------------------------------------------------
# Source-path tracking — the UI shows "規則引擎" / "Claude Haiku 模型"
# based on which path actually produced the parse.
# ---------------------------------------------------------------------------


def test_rules_only_mode_reports_rule_unavailable_source(
    teacher: TeacherRecord, monkeypatch,
) -> None:
    """When provider is ``rules``, the source flag pins ``rule_only``.

    The legacy provider name distinguishes deliberate rule-only setups
    (tests, demos) from the "LLM is configured but not needed" case.
    """
    monkeypatch.setenv("DJANGO_NL_PROVIDER", "rules")
    _make_course(
        teacher, "S1", "資料結構",
        timeslots=[{"day": 1, "period": 3}],
    )
    response = Client().get("/search/nl/?q=週一的課")
    assert response.status_code == 200
    assert response.context["nl_source"] == "rule_only"


def test_hybrid_without_api_key_reports_unavailable(
    teacher: TeacherRecord, monkeypatch,
) -> None:
    """Hybrid provider + no ``ANTHROPIC_API_KEY`` → ``rule_unavailable``.

    This is the live prod state today: the env var hasn't been set on
    Railway yet, so the LLM parser is never wired up and every query
    is served by the rule engine.
    """
    monkeypatch.setenv("DJANGO_NL_PROVIDER", "hybrid")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    _make_course(
        teacher, "S2", "演算法概論",
        timeslots=[{"day": 2, "period": 4}],
    )
    response = Client().get("/search/nl/?q=週二的演算法")
    assert response.status_code == 200
    assert response.context["nl_source"] == "rule_unavailable"
