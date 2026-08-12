"""Group A views — UC-1 course search, UC-2 natural-language search.

Owner: 呂益鈞
"""
import json
import logging
import os
from datetime import date

from django.core.cache import cache
from django.core.paginator import Paginator
from django.core.serializers.json import DjangoJSONEncoder
from django.db.models import Avg, Count, Max, Q, Sum
from django.http import HttpRequest

from apps.core import semester as current_semester
from apps.core.json_utils import safe_json_for_script
from apps.core.models import (
    CourseOffering,
    CourseRecord,
    CourseTermScheduleOverride,
    StudentCourseEnrollmentRecord,
    StudentRecord,
)
from apps.core.services import course_record_to_domain, school_period_map
from apps.core.term_schedule import current_term_index
from apps.core.views import MobileAwareView, resolve_authenticated_student
from apps.courses.services import llm_throttle
from apps.planner.models import TimetableVersionRecord
from apps.planner.services import (
    _student_with_enrollments,
    candidate_pool_count,
    empty_slots_for_student,
    slot_recommender_for_student,
)
from apps.reviews.models import GradeDistributionRecord, ReviewRecord
from domain.core.student import Student
from domain.core.timeslot import TimeSlot
from domain.search.filter_strategy import (
    CategoryFilter,
    ConflictFilter,
    CreditsFilter,
    DayFilter,
    DepartmentFilter,
    FreeDayFilter,
    InstructorFilter,
    NLQueryCommand,
    PeriodRangeFilter,
    PeriodStartFilter,
    RatingFilter,
    SearchContext,
    SubjectKeywordFilter,
    TimeSlotGridFilter,
)
from domain.search.llm_parser import AnthropicLLMParser
from domain.search.mlservice import NLQueryDispatcher
from domain.search.nl_parser import ParsedQuery, RuleBasedNLParser
from domain.search.search_facade import SearchFacade

logger = logging.getLogger(__name__)

# Default page size for the search result grids. Keeps the rendered HTML
# under ~200 KB even when the live NTNU catalog of 13k+ rows is loaded.
SEARCH_PAGE_SIZE = 50

# --- Search-stats cache (review F17) -----------------------------------------
# ``_annotated_courses_with_stats`` scans CourseRecord, GradeDistributionRecord
# and ReviewRecord and materializes ~13.5k domain objects on EVERY search /
# NL-search / batch-add GET. Its output carries no per-user data (the live
# enrollment count is a global total, not a per-student marker), so it is safe
# to compute once and share across requests and users. We cache the whole
# ``(domain_courses, stats)`` blob under a key that folds in a cheap data
# fingerprint (row counts of the source tables), so any add / remove /
# hide-unhide / enrollment change flips the key and a stale blob is never
# served after a mutation that changes the result set. A short TTL backstops
# in-place edits (capacity / timeslot / rating value) that keep the counts
# constant — the kind of staleness F17 explicitly tolerates for non-realtime
# stats. Per-user data (already-enrolled markers, the logged-in student's
# schedule) is computed OUTSIDE this cache by each view, so nothing
# personalized ever enters the shared entry.
SEARCH_STATS_CACHE_TTL = 300  # seconds; 5-minute backstop for in-place edits.
SEARCH_STATS_CACHE_VERSION = "v1"

# Grid label → ``TimeSlot.period`` integer mapping.
#
# The mapping is school-specific: NTNU labels its periods "1"..."10"
# then "A"..."E" (1..15 integer), while other schools may number 1..14
# or use different codes. We treat the NTNU sequence below as the
# default in-memory layout because the UC-1 grid template is currently
# rendered for the NTNU schedule. ``_period_to_int_for(school)`` looks
# up the canonical ``period_code → period_int`` map from
# ``SchoolPeriodSchedule`` so adding another school does not require
# editing this file.
#
# Earlier revisions had ``"0"`` at index 0 plus a ``+1`` offset, which
# accidentally shifted the whole grid by one (a user clicking period 3
# filtered for period 4). The current layout matches both the JS grid
# in ``static/js/timeslot-grid.js`` and the seed-data integer literally.
NTNU_DEFAULT_PERIODS: tuple[str, ...] = (
    "1", "2", "3", "4", "5", "6", "7", "8", "9", "10",
    "A", "B", "C", "D", "E",
)
# Kept as a module-level alias for legacy NTNU-only callers; new code
# should call ``_period_to_int_for(school, campus)`` so multi-school
# deployments resolve correctly.
ALL_PERIODS: tuple[str, ...] = NTNU_DEFAULT_PERIODS
PERIOD_TO_INT: dict[str, int] = {
    code: i + 1 for i, code in enumerate(NTNU_DEFAULT_PERIODS)
}


def _period_to_int_for(school: str, campus: str = "") -> dict[str, int]:
    """Return ``{period_code: 1-based int}`` for one (school, campus).

    Pulls live rows from ``SchoolPeriodSchedule`` so a new school only
    needs ``setup_schedules`` to be runnable. Falls back to the NTNU
    layout if the schedule is missing so a fresh dev DB still serves
    the grid.
    """
    schedule = school_period_map(school, campus)
    if not schedule:
        return dict(PERIOD_TO_INT)
    ordered = sorted(schedule.items(), key=lambda kv: kv[1][0])
    return {code: idx + 1 for idx, (code, _) in enumerate(ordered)}


def _viewer_school(request) -> str:
    """Best-effort look-up of the requester's home school.

    Returns ``"ntnu"`` for anonymous users or accounts without a
    matching ``StudentRecord`` — both fall back to the NTNU grid that
    the search template currently renders.
    """
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return "ntnu"
    try:
        return StudentRecord.objects.values_list("school", flat=True).get(
            student_id=user.username,
        ) or "ntnu"
    except StudentRecord.DoesNotExist:
        return "ntnu"


def course_to_dict(course):
    """Convert domain Course object to dictionary for JSON serialization."""
    return {
        'id': course.code,
        'name': course.name,
        'teacher': course.teacher.name,
        'credits': course.credits,
        'slots': [
            {'d': slot.day, 'p': slot.period}
            for slot in course.timeslots
        ]
    }


def _rating_color(rating: float) -> str:
    if rating >= 4:
        return 'var(--success-500)'
    if rating >= 3:
        return 'var(--accent-500)'
    return 'var(--danger-500)'


def course_to_card_dict(
    course,
    *,
    capacity: int = 0,
    enrolled: int = 0,
    annotation: str = "",
    a_plus_pct: float | None = None,
    avg_workload: float | None = None,
    avg_rating: float | None = None,
    avg_teaching: float | None = None,
    avg_content: float | None = None,
    avg_grading: float | None = None,
) -> dict:
    """Convert domain Course to card display format for search results.

    Args:
        course: Domain course object.
        capacity: Course capacity from CourseRecord. 0 means unknown.
        enrolled: Live enrollment count (PLANNED + ENROLLED rows). 0 means
            no current registrations.
        a_plus_pct: Latest GradeDistributionRecord A+ rate for the course,
            or None when no grade data exists. Falls back to the domain
            ``get_grade_dist()`` hook (which currently always reports 0).
        avg_workload: Mean review workload, or None when unreviewed. Only
            consumed by the view-level workload filter today; accepted here
            so the per-course stats dict can be splatted straight in.
        avg_rating / avg_teaching / avg_content / avg_grading: real review
            aggregates from ``_annotated_courses_with_stats``. The domain
            ``get_avg_rating()`` is a 0.0 stub, so these are the only
            source of non-zero card ratings; ``None`` renders as 0 (the
            template shows an empty bar for unreviewed courses).

    Returns:
        Dictionary with all fields needed for template rendering.
    """
    day_map = {1: '一', 2: '二', 3: '三', 4: '四', 5: '五', 6: '六', 7: '日'}
    slots_display = ', '.join(
        f"週{day_map.get(slot.day, slot.day)} {slot.period}節"
        for slot in course.timeslots
    )

    # ``None`` means no GradeDistributionRecord exists — keep that
    # distinct from a real 0% so cards can say 無資料 instead of the
    # misleading "A+率: 0%" (tester screenshots showed every card at 0%
    # because the domain fallback is a 0-stub).
    a_plus_known = a_plus_pct is not None
    if a_plus_pct is None:
        grade_dist = course.get_grade_dist()
        a_plus_pct = grade_dist.a_plus_pct if grade_dist else 0.0
    a_plus_pct = int(a_plus_pct or 0)

    overall = round(avg_rating, 1) if avg_rating else 0.0
    rating_teach = round(avg_teaching, 1) if avg_teaching else 0.0
    rating_content = round(avg_content, 1) if avg_content else 0.0
    rating_grade = round(avg_grading, 1) if avg_grading else 0.0

    rating_teach_pct = int((rating_teach / 5) * 100) if rating_teach else 0
    rating_content_pct = int((rating_content / 5) * 100) if rating_content else 0
    rating_grade_pct = int((rating_grade / 5) * 100) if rating_grade else 0

    return {
        'code': course.code,
        'name': course.name,
        # Hover info: the 通識 admission-cohort note stripped from the
        # display name (empty for most courses).
        'annotation': annotation,
        'teacher_name': course.teacher.name,
        'credits': course.credits,
        'category': course.category_label(),
        'timeslots_display': slots_display,
        'rating': overall,
        'a_plus_pct': a_plus_pct,
        'a_plus_known': a_plus_known,
        'show_aplus_badge': a_plus_known and a_plus_pct >= 30,
        'enrolled': enrolled,
        'capacity': capacity,
        'rating_teach': rating_teach,
        'rating_content': rating_content,
        'rating_grade': rating_grade,
        'rating_teach_pct': rating_teach_pct,
        'rating_content_pct': rating_content_pct,
        'rating_grade_pct': rating_grade_pct,
        'rating_teach_color': _rating_color(rating_teach),
        'rating_content_color': _rating_color(rating_content),
        'rating_grade_color': _rating_color(rating_grade),
    }


def _search_stats_fingerprint() -> str:
    """Value-sensitive data-version signature for the cached stats blob.

    Folds, for every table
    :func:`_compute_annotated_courses_with_stats` reads, both the row
    count AND a ``Sum`` over exactly the columns that feed the output.
    Row counts catch add / remove / hide-unhide; the sums catch in-place
    edits that keep the count constant (an admin correcting a course
    capacity or an A+ rate, a reviewer changing a score), so the cache
    key flips the moment any observable input changes rather than only
    when a row appears or disappears. The short TTL is a last-resort
    backstop for the handful of inputs no cheap aggregate can see
    (JSON ``timeslots`` edits, a grade row's ``year`` being repointed).

    Four indexed aggregate queries — far cheaper than the full-catalog
    materialization and the three full-table scans they guard, and the
    review aggregation uses ``Sum`` (not ``Avg``) so it never collides
    with the guarded aggregation's ``AVG`` SQL.
    """
    # Course adds / removes plus in-place capacity edits (the "12/50"
    # denominator). timeslots is JSON and can't be summed — TTL-backstopped.
    course_sig = CourseRecord.objects.aggregate(
        n=Count("id"), cap=Sum("capacity"),
    )
    # Grade adds / removes plus in-place ``a_plus_rate`` corrections (the
    # only grade column the card / A+ filter / A+ sort read).
    grade_sig = GradeDistributionRecord.objects.aggregate(
        n=Count("id"), ap=Sum("a_plus_rate"),
    )
    # is_hidden=False mirrors the aggregation's own filter, so hiding a
    # review moves ``n`` and editing any score moves the matching sum —
    # both flip the key. One query for the whole review signature.
    review_sig = ReviewRecord.objects.filter(is_hidden=False).aggregate(
        n=Count("id"),
        r=Sum("rating"),
        t=Sum("teaching_quality"),
        c=Sum("content_depth"),
        w=Sum("workload"),
        g=Sum("grading_sweetness"),
    )
    # live_enrolled counts PLANNED + ENROLLED together, so a status move
    # WITHIN that set leaves every course's count unchanged; only entering
    # or leaving the set matters, which the count captures. Scoped to the
    # current term exactly like the annotation it fingerprints, so the key
    # moves when (and only when) the displayed number can.
    live_enroll_count = StudentCourseEnrollmentRecord.objects.filter(
        semester=current_semester.CODE,
        status__in=[
            StudentCourseEnrollmentRecord.Status.PLANNED,
            StudentCourseEnrollmentRecord.Status.ENROLLED,
        ],
    ).count()
    # The cards' 時段 and the time filters read this term's offerings and
    # teacher overrides (``apps.core.term_schedule``), so an import or a
    # UC-18 edit must flip the key too. ``updated_at`` catches an
    # in-place edit that leaves the row count constant. The one input no
    # cheap aggregate sees is a CourseOfferingTimeSlot rewrite that does
    # not touch its offering row; the TTL below backstops that, and an
    # import is followed by a redeploy anyway.
    offering_sig = CourseOffering.objects.filter(
        year=current_semester.YEAR, term=current_semester.TERM,
    ).aggregate(n=Count("id"), t=Max("updated_at"))
    override_sig = CourseTermScheduleOverride.objects.filter(
        year=current_semester.YEAR, term=current_semester.TERM,
    ).aggregate(n=Count("id"), t=Max("updated_at"))
    parts = (
        current_semester.CODE,
        course_sig["n"], course_sig["cap"],
        grade_sig["n"], grade_sig["ap"],
        review_sig["n"], review_sig["r"], review_sig["t"],
        review_sig["c"], review_sig["w"], review_sig["g"],
        live_enroll_count,
        offering_sig["n"], _stamp(offering_sig["t"]),
        override_sig["n"], _stamp(override_sig["t"]),
    )
    return ":".join(str(p) for p in parts)


def _stamp(moment) -> str:
    """Compact a datetime for use inside a cache key.

    ``str(datetime)`` contains spaces, which memcached rejects (Django
    warns with ``CacheKeyWarning``); microsecond precision keeps two
    edits in the same second distinguishable.
    """
    return "0" if moment is None else moment.strftime("%Y%m%d%H%M%S%f")


def _search_stats_cache_key() -> str:
    """Build the fingerprinted default-cache key for the stats blob."""
    return (
        f"courses:annotated_stats:{SEARCH_STATS_CACHE_VERSION}:"
        f"{_search_stats_fingerprint()}"
    )


def _annotated_courses_with_stats():
    """Cached wrapper over :func:`_compute_annotated_courses_with_stats`.

    On a cache hit the three full-table scans and the ~13.5k-object
    domain materialization are skipped entirely; only the four cheap
    fingerprint aggregates run. On a miss we compute once and store the
    ``(domain_courses, stats)`` blob under the fingerprinted key with a
    short TTL. Django's cache pickles on set and unpickles on get, so
    every caller receives a fresh copy — mutating the returned list or
    stats dict cannot corrupt the shared entry.

    The blob is global: it holds no per-user markers, so sharing it
    between anonymous and logged-in requests cannot leak personalized
    data (each view derives already-enrolled / schedule state
    separately, off this cache).
    """
    key = _search_stats_cache_key()
    cached = cache.get(key)
    if cached is not None:
        return cached
    result = _compute_annotated_courses_with_stats()
    cache.set(key, result, SEARCH_STATS_CACHE_TTL)
    return result


def _compute_annotated_courses_with_stats():
    """Return all CourseRecords with per-course display / filter stats.

    Builds a per-code stats dict alongside the domain course list so cards
    can show real numbers and the view-level inclusive filters (A+ rate,
    workload) have data to work with. Keys per course code:

    - ``capacity`` / ``enrolled`` — int counters for the "12/50" corner.
    - ``a_plus_pct`` — the latest ``GradeDistributionRecord.a_plus_rate``
      for the course as a 0-100 percent, or ``None`` when no grade data
      exists.
    - ``avg_workload`` — mean ``ReviewRecord.workload`` over reviews that
      scored the dimension (> 0), or ``None`` when none did.

    The A+ / workload aggregates run as separate queries instead of extra
    ``annotate`` joins so the enrollment ``Count`` isn't inflated by JOIN
    row multiplication.

    ``live_enrolled`` is scoped to the current term because it is rendered
    as the numerator of the "12/50" corner, and ``capacity`` is a
    per-term number that ``EnrollView._eligibility_gate`` compares against
    current-term rows only. Counting every term made a course that still
    had free seats read as 60/50 while enrollment kept succeeding.
    """
    records = (
        CourseRecord.objects
        .select_related("teacher")
        .annotate(
            live_enrolled=Count(
                "enrollments",
                filter=Q(
                    enrollments__semester=current_semester.CODE,
                    enrollments__status__in=[
                        StudentCourseEnrollmentRecord.Status.PLANNED,
                        StudentCourseEnrollmentRecord.Status.ENROLLED,
                    ],
                ),
            ),
        )
    )
    records = list(records)
    # One index for the whole catalog: resolving each row's term
    # schedule on its own would put three queries behind every one of
    # the ~13.5K courses this function materializes.
    term_index = current_term_index(records)
    domain_courses = [
        course_record_to_domain(r, index=term_index) for r in records
    ]

    # Latest grade-distribution row per course — ascending year order so
    # later years overwrite earlier ones in the dict build. The model
    # stores rates as 0-1 fractions (see apps/reviews/services.py), so
    # convert to the 0-100 percent scale the cards and the min_a_plus_pct
    # filter speak.
    aplus_by_id: dict[int, float] = {}
    for course_id, a_plus_rate in (
        GradeDistributionRecord.objects
        .order_by("year")
        .values_list("course_id", "a_plus_rate")
    ):
        aplus_by_id[course_id] = round(a_plus_rate * 100)

    # Per-course review aggregates in one query. A ``0`` in any dimension
    # means the reviewer skipped it, so each Avg carries its own ``> 0``
    # filter; ``None`` means nobody scored that dimension and the
    # inclusive filters / card renderer treat it as "unknown".
    review_aggs: dict[int, dict] = {
        row["course_id"]: row
        for row in (
            ReviewRecord.objects
            # B3: moderated reviews must not move card ratings / A+ chips.
            .filter(is_hidden=False)
            .values("course_id")
            .annotate(
                avg_workload=Avg("workload", filter=Q(workload__gt=0)),
                avg_rating=Avg("rating", filter=Q(rating__gt=0)),
                avg_teaching=Avg(
                    "teaching_quality", filter=Q(teaching_quality__gt=0),
                ),
                avg_content=Avg(
                    "content_depth", filter=Q(content_depth__gt=0),
                ),
                avg_grading=Avg(
                    "grading_sweetness", filter=Q(grading_sweetness__gt=0),
                ),
            )
        )
    }

    stats = {
        r.code: {
            "capacity": r.capacity,
            "enrolled": r.live_enrolled,
            # 通識 admission-cohort note (empty for most courses); cards
            # surface it as hover info while the name stays clean.
            "annotation": r.name_annotation,
            "a_plus_pct": aplus_by_id.get(r.id),
            "avg_workload": (review_aggs.get(r.id) or {}).get("avg_workload"),
            # Real review aggregates — the domain ``get_avg_rating()`` is a
            # 0.0 stub, so card displays / sorts / the rating chip all read
            # from here instead. ``None`` = no review scored the dimension.
            "avg_rating": (review_aggs.get(r.id) or {}).get("avg_rating"),
            "avg_teaching": (review_aggs.get(r.id) or {}).get("avg_teaching"),
            "avg_content": (review_aggs.get(r.id) or {}).get("avg_content"),
            "avg_grading": (review_aggs.get(r.id) or {}).get("avg_grading"),
        }
        for r in records
    }
    return domain_courses, stats


# ---------------------------------------------------------------------------
# Home page constants
# ---------------------------------------------------------------------------
# Semester calendar entries surfaced on the home page, keyed by the term
# they describe. There is no AcademicCalendarRecord model yet, so the
# data lives as a Python constant rather than as hardcoded HTML in the
# template. When the project grows an AcademicCalendarRecord this dict is
# what the fixture should seed.
#
# The sidebar heading is the LIVE 本學期 code, so this must be keyed by
# term: it used to be one flat spring-2026 tuple whose 開學 row
# interpolated ``current_semester.CODE``, which meant the day the term
# rolled the page would state 115-1 開學 above a February 2026 date. A
# term with no entry here renders an empty state instead, because a wrong
# date under an authoritative heading is worse than no date.
#
# Every row is copied from the 學年度行事曆 published by NTNU 教務處
# (aa.ntnu.edu.tw/zh_tw/Calender), 日間學制 rows: 114 學年度 (本校第387次
# 行政會議通過, 114年10月28日1141030110號簽修訂) and 115 學年度 (本校第391次
# 行政會議通過). Nothing here is estimated. The rows used to be week-level
# guesses — 加退選截止 3/1 when the registrar's own deadlines are 退選 3/8
# and 加選 3/9, 暑假開始 6/27 when it is 6/15 — and the sidebar heading is
# the authoritative 本學期 code, so a student reads them as the office's
# dates and misses a deadline by a week. If the office has not published
# a term's calendar yet, leave the term out: the empty state below is
# honest, an approximation is not. Every date must sit inside its own
# term's calendar window.
#
# 考試週 rows carry the FIRST day of the registrar's examination week
# (期中考試 114-2 4/13-18, 115-1 10/26-31; 期末考試 114-2 6/8-13, 115-1
# 12/21-26); the calendar adds 請以授課教師所訂日期為準, which is why the
# label says 週 rather than naming a single examination.
NTNU_KEY_DATES_BY_TERM: dict[str, tuple[dict, ...]] = {
    "114-2": (
        {"date": date(2026, 2, 23), "label": "114-2 開學", "kind": "past"},
        {"date": date(2026, 3, 8),  "label": "退選截止",    "kind": "past"},
        {"date": date(2026, 3, 9),  "label": "加選截止",    "kind": "past"},
        {"date": date(2026, 4, 13), "label": "期中考週",    "kind": "past"},
        {"date": date(2026, 6, 8),  "label": "期末考週",    "kind": "neutral"},
        {"date": date(2026, 6, 15), "label": "暑假開始",    "kind": "neutral"},
    ),
    "115-1": (
        {"date": date(2026, 9, 7),  "label": "115-1 開學", "kind": "neutral"},
        {"date": date(2026, 9, 20), "label": "退選截止",    "kind": "neutral"},
        {"date": date(2026, 9, 21), "label": "加選截止",    "kind": "neutral"},
        {"date": date(2026, 10, 26), "label": "期中考週",   "kind": "neutral"},
        {"date": date(2026, 12, 21), "label": "期末考週",   "kind": "neutral"},
        {"date": date(2026, 12, 28), "label": "寒假開始",   "kind": "neutral"},
    ),
}


def current_term_key_dates() -> tuple[dict, ...]:
    """Key dates for the configured term, or ``()`` when we have none."""
    return NTNU_KEY_DATES_BY_TERM.get(current_semester.CODE, ())
# Alias the project-wide semester label. The hero greeting and per-version
# rows downstream read from this name; the value lives in
# ``apps.core.semester`` so the term rollover is a one-line edit.
CURRENT_SEMESTER_LABEL = current_semester.LABEL


def _build_key_dates(today: date) -> list[dict]:
    """Project the configured term's key dates into template rows.

    When every entry has already passed (e.g. the home page is loaded
    during the summer recess before 114-3 fixtures land) the sidebar
    used to show five "已結束" badges in a row, which is noise without
    any signal. In that case we collapse the list to a single empty-
    state row so the section reads as "semester is over, calendar will
    refresh later" rather than five identical past markers.

    A term we hold no calendar for (any term after a rollover, until
    ``NTNU_KEY_DATES_BY_TERM`` is extended) gets its own empty state
    naming the term, so the sidebar never re-labels another term's dates
    as 本學期.
    """
    entries = current_term_key_dates()
    if not entries:
        logger.info(
            "no home-page academic calendar for term %s; rendering the "
            "empty state (extend NTNU_KEY_DATES_BY_TERM at rollover)",
            current_semester.CODE,
        )
        return [
            {
                "date_label": "",
                "label": f"{current_semester.CODE} 校曆尚未更新",
                "kind": "neutral",
                "is_past": False,
                "is_today": False,
                "is_empty_state": True,
            }
        ]
    rows = [
        {
            "date_label": f"{d['date'].month}/{d['date'].day}",
            "label": d["label"],
            "kind": d["kind"],
            "is_past": d["date"] < today,
            "is_today": d["date"] == today,
        }
        for d in entries
    ]
    if rows and all(r["is_past"] for r in rows):
        return [
            {
                "date_label": "",
                "label": "本學期已結束 — 暑期校曆稍後更新",
                "kind": "neutral",
                "is_past": False,
                "is_today": False,
                "is_empty_state": True,
            }
        ]
    return rows


def _build_home_payload(
    student_record: StudentRecord | None,
) -> dict:
    """Aggregate every block the home page renders into one payload.

    The view passes the JSON form into the template under
    ``home_payload_json`` so the same data is available for inline JS
    enhancements; the structured Python dict is also kept on the
    context so Django can render the page server-side without
    JavaScript.

    Returns a dict shaped like::

        {
            "available": bool,
            "student": {name, department, grade, student_id} | None,
            "stats": {credits_done, credits_target, course_count, ...},
            "week_events": [{day, period_label, course_code, course_name, ...}],
            "todos": [{kind, label, target_url}],
            "recommendations": [{code, name, teacher, credits, period_label, ...}],
            "recent_reviews": [{course_code, course_name, rating, body, ...}],
            "following_teachers": [{name, department, courses_str, a_plus_pct}],
            "conflicts": [{a_name, b_name, day, period_label}],
            "key_dates": [{date_label, label, kind, is_past, is_today}],
            "semester_label": "...",
        }

    When ``student_record`` is None we return ``available=False`` and
    empty lists so the template still renders cleanly.
    """
    today = date.today()
    key_dates = _build_key_dates(today)

    if student_record is None:
        return {
            "available": False,
            "student": None,
            "stats": {
                "credits_done": 0,
                "credits_target": 0,
                "credits_target_percent": 0,
                "current_credits": 0,
                "course_count": 0,
                "candidate_pool": 0,
                "version_count": 0,
            },
            "week_events": [],
            "todos": [],
            "recommendations": [],
            "recent_reviews": _recent_reviews_snapshot(),
            "following_teachers": [],
            "conflicts": [],
            "key_dates": key_dates,
            "semester_label": CURRENT_SEMESTER_LABEL,
        }

    student = _student_with_enrollments(student_record)
    enrolled = student.enrolled_courses
    current_credits = sum(course.credits for course in enrolled)

    # F07-1: the candidate pool is the CandidatePoolRecord written by the
    # 加入候選 endpoints, NOT the PLANNED enrollment rows. Counting PLANNED
    # rows mislabeled the pool — a student with real candidates but no
    # PLANNED row saw 「候選池為空」, and PLANNED rows created elsewhere
    # inflated the number. Read the real pool instead.
    candidate_pool = candidate_pool_count(student_record)

    # Graduation progress — the F31 canonical 已修/應修總學分 pair, shared
    # with the UC-6 dashboard, UC-7 feasibility and UC-9 planner so the same
    # student never reads four different totals. 應修 is the identity's
    # graduation minimum, never a hardcoded 128; a student with no identity
    # gets 0 (rendered as 未設定). Falls back to 0 on any failure so the page
    # still renders if the graduation app hasn't been seeded.
    try:
        from apps.graduation.services import student_credit_totals

        credits_done, credits_target = student_credit_totals(student_record)
    except Exception:  # noqa: BLE001 — defensive on the dashboard
        credits_done, credits_target = 0, 0
    credits_target_percent = (
        int(min(100, round(credits_done / credits_target * 100)))
        if credits_target else 0
    )

    version_count = TimetableVersionRecord.objects.filter(
        student=student_record,
    ).count()

    # Pair-wise conflict detection on whatever the student already has
    # on the schedule. Surfaces the first detected clash to the alert
    # card; the planner page does the full UI for resolving them.
    conflicts: list[dict] = []
    for i in range(len(enrolled)):
        for j in range(i + 1, len(enrolled)):
            if enrolled[i].conflicts(enrolled[j]):
                clash_slot = _first_overlapping_slot(enrolled[i], enrolled[j])
                conflicts.append(
                    {
                        "a_code": enrolled[i].code,
                        "a_name": enrolled[i].name,
                        "b_code": enrolled[j].code,
                        "b_name": enrolled[j].name,
                        "day_label": _DAY_LABEL.get(clash_slot.day, "?") if clash_slot else "",
                        "period_label": _period_label(clash_slot.period) if clash_slot else "",
                    }
                )

    # Week grid — group the student's enrolled course timeslots by day.
    week_events = _week_events_from_enrolled(enrolled, conflicts)

    # Recommendations — feed the student's empty slots into the
    # SlotRecommender, take the top 4 by rating.
    recommender = slot_recommender_for_student(student)
    free_slots = empty_slots_for_student(student)
    enrolled_codes = {c.code for c in enrolled}
    rec_candidates = [
        c for c in recommender.recommend(student, free_slots)
        if c.code not in enrolled_codes
    ]
    # The domain ``get_avg_rating()`` is a 0.0 stub for catalog courses,
    # so the recommender's rating sort is an arbitrary tie and the card
    # used to show "平均評分 0.0" while claiming to be rating-sorted. Pull
    # the real review averages and re-rank required-first, then by real
    # rating, so the home card surfaces relevant, reputable courses and
    # only shows a rating when one actually exists.
    rec_codes = [c.code for c in rec_candidates]
    real_ratings = {
        row["course__code"]: row["avg"]
        for row in (
            ReviewRecord.objects
            .filter(course__code__in=rec_codes, rating__gt=0, is_hidden=False)
            .values("course__code")
            .annotate(avg=Avg("rating"))
        )
    }
    rec_candidates.sort(
        key=lambda c: (
            0 if getattr(c, "category", "") == "required" else 1,
            -(real_ratings.get(c.code) or 0.0),
            c.code,
        )
    )
    rec_courses = rec_candidates[:4]
    recommendations = [
        {
            "code": c.code,
            "name": c.name,
            "teacher": c.teacher.name if c.teacher else "",
            "credits": c.credits,
            "slot_label": _slot_summary(c),
            "category": c.category_label(),
            "rating": (
                round(real_ratings[c.code], 1)
                if c.code in real_ratings else None
            ),
            "rating_known": c.code in real_ratings,
        }
        for c in rec_courses
    ]

    # Following teachers — proxy "follow" as "teaches a course the
    # student is currently taking", until a real Follow model exists.
    following_teachers = _followed_teachers(enrolled)

    todos = _build_todos(
        student_record=student_record,
        conflicts=conflicts,
        candidate_pool=candidate_pool,
        key_dates=current_term_key_dates(),
        today=today,
    )

    return {
        "available": True,
        "student": {
            "student_id": student.student_id,
            "name": student.name,
            "department": student.department,
            "grade": student.grade,
        },
        "stats": {
            "credits_done": credits_done,
            "credits_target": credits_target,
            "credits_target_percent": credits_target_percent,
            "current_credits": current_credits,
            "course_count": len(enrolled),
            "candidate_pool": candidate_pool,
            "version_count": version_count,
        },
        "week_events": week_events,
        "todos": todos,
        "recommendations": recommendations,
        "recent_reviews": _recent_reviews_snapshot(),
        "following_teachers": following_teachers,
        "conflicts": conflicts,
        "key_dates": key_dates,
        "semester_label": CURRENT_SEMESTER_LABEL,
    }


_DAY_LABEL = {1: "一", 2: "二", 3: "三", 4: "四", 5: "五", 6: "六", 7: "日"}
_PERIOD_LABEL_BY_INT = {i + 1: code for i, code in enumerate(NTNU_DEFAULT_PERIODS)}


def _period_label(period_int: int) -> str:
    """Render the 1..15 period integer as the school's period code ("3" / "A")."""
    return _PERIOD_LABEL_BY_INT.get(period_int, str(period_int))


def _slot_summary(course) -> str:
    if not course.timeslots:
        return "—"
    parts = []
    for slot in course.timeslots:
        parts.append(
            f"週{_DAY_LABEL.get(slot.day, slot.day)}{_period_label(slot.period)}",
        )
    return " · ".join(parts)


def _first_overlapping_slot(a, b):
    for sa in a.timeslots:
        for sb in b.timeslots:
            if sa.overlaps(sb):
                return sa
    return None


def _week_events_from_enrolled(enrolled, conflicts) -> list[dict]:
    """Flatten enrolled courses into [{day, period_label, ...}] rows.

    The home grid only shows weekdays 1..5 — Sat/Sun courses are not
    rendered (they would need a wider grid, and the demo flow doesn't
    feature weekend courses).
    """
    conflict_pairs = {
        tuple(sorted([c["a_code"], c["b_code"]]))
        for c in conflicts
    }
    conflict_codes: set[str] = set()
    for c in conflicts:
        conflict_codes.add(c["a_code"])
        conflict_codes.add(c["b_code"])
    rows: list[dict] = []
    for course in enrolled:
        warning = any(
            tuple(sorted([course.code, other_code])) in conflict_pairs
            for other_code in conflict_codes
        )
        for slot in course.timeslots:
            if slot.day < 1 or slot.day > 5:
                continue
            rows.append(
                {
                    "day": slot.day,
                    "day_label": _DAY_LABEL.get(slot.day, "?"),
                    "period_int": slot.period,
                    "period_label": _period_label(slot.period),
                    "course_code": course.code,
                    "course_name": course.name,
                    "teacher": course.teacher.name if course.teacher else "",
                    "is_conflict": warning,
                }
            )
    rows.sort(key=lambda r: (r["day"], r["period_int"]))
    return rows


def _followed_teachers(enrolled) -> list[dict]:
    """Distinct teachers across the student's enrolled courses, with the
    list of course names they currently teach for the student."""
    seen: dict[str, dict] = {}
    for course in enrolled:
        if not course.teacher:
            continue
        key = course.teacher.email or course.teacher.name
        entry = seen.setdefault(
            key,
            {
                "name": course.teacher.name,
                "department": course.teacher.department,
                "title": course.teacher.title,
                "courses": [],
            },
        )
        entry["courses"].append(course.name)
    rows = []
    for entry in seen.values():
        rows.append(
            {
                "name": entry["name"],
                "department": entry["department"],
                "title": entry["title"],
                "courses_str": " · ".join(entry["courses"]),
                # Avatar initial — first character of the teacher's
                # display name. Pure cosmetic so an empty name still
                # renders something.
                "avatar_initial": entry["name"][:1] if entry["name"] else "·",
            }
        )
    return rows


def _recent_reviews_snapshot(limit: int = 3) -> list[dict]:
    """Latest review rows, joined to the course they're for."""
    rows = []
    for review in (
        ReviewRecord.objects
        # B3: hidden reviews never surface in the home 最近評價 snapshot.
        .filter(is_hidden=False)
        .select_related("course")
        .order_by("-id")[:limit]
    ):
        body = (review.body or "").strip()
        rows.append(
            {
                "course_code": review.course.code if review.course_id else "",
                "course_name": review.course.name if review.course_id else "未知課程",
                "rating": review.rating,
                "snippet": body[:60] + ("…" if len(body) > 60 else ""),
                "is_anonymous": review.is_anonymous,
            }
        )
    return rows


def _build_todos(
    *, student_record, conflicts, candidate_pool, key_dates, today,
) -> list[dict]:
    """Surface the actionable items for the home to-do list."""
    todos: list[dict] = []
    if conflicts:
        first = conflicts[0]
        todos.append(
            {
                "tone": "danger",
                "badge": "急 · 今日",
                "label": (
                    f"解決 {first['a_name']} 與 {first['b_name']} 的時段衝堂"
                ),
                "target_url": "/planner/",
                "target_label": "前往課表 →",
            }
        )

    if candidate_pool > 0:
        todos.append(
            {
                "tone": "warn",
                "badge": "候選池",
                "label": (
                    f"候選池中還有 {candidate_pool} 門課待決定"
                ),
                "target_url": "/planner/",
                "target_label": "決定加入 →",
            }
        )

    for entry in key_dates:
        if entry["date"] < today:
            continue
        days_left = (entry["date"] - today).days
        if days_left > 30:
            continue
        todos.append(
            {
                "tone": "warn" if days_left <= 7 else "neutral",
                "badge": f"{entry['date'].month}/{entry['date'].day}",
                "label": entry["label"],
                "target_url": None,
                "target_label": f"還有 {days_left} 天" if days_left else "今日",
            }
        )

    if not todos:
        todos.append(
            {
                "tone": "neutral",
                "badge": "本學期",
                "label": "目前沒有待辦事項",
                "target_url": None,
                "target_label": "",
            }
        )
    return todos


class HomeView(MobileAwareView):
    """P0 home / dashboard.

    Renders the personalized landing page for a logged-in student.
    All data comes from the live ORM via ``_build_home_payload``;
    anonymous viewers see the same layout in a "not yet logged in"
    state with empty lists rather than a redirect, so the page is
    still useful as a landing target.
    """

    template_name = "courses/home.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        student_record = resolve_authenticated_student(self.request)
        payload = _build_home_payload(student_record)
        context["home_payload"] = payload
        context["home_payload_json"] = safe_json_for_script(
            payload, cls=DjangoJSONEncoder, ensure_ascii=False,
        )
        # ``next`` target for the recommendation cards' 加入候選 POST forms
        # (F27/F29a): current URL minus the one-shot banner params.
        context["candidate_next"] = _path_without_banner_params(self.request)
        return context


class BaseCourseView(MobileAwareView):
    """Shared logic between UC-1 SearchView and UC-2 NLSearchView."""

    def _get_student_domain(self) -> Student | None:
        """Hydrate the logged-in student into a domain object with enrollments.

        Returns None if there is no authenticated user or no matching
        ``StudentRecord``.

        The enrollment set comes from the one shared definition in
        ``apps.planner.services._student_with_enrollments`` (this term's
        PLANNED + ENROLLED rows). This used to be an open-coded copy of
        that query WITHOUT the semester clause, so ``ConflictFilter``
        dropped a course from 不衝堂 results whose only clash was a row
        from a term that had already ended.
        """
        if not self.request.user.is_authenticated:
            return None

        try:
            student_record = StudentRecord.objects.get(
                student_id=self.request.user.username,
            )
        except StudentRecord.DoesNotExist:
            return None

        return _student_with_enrollments(student_record)


def _safe_int(value, default):
    """Return ``int(value)`` or ``default`` when conversion fails.

    Used to validate query-string parameters that originate from the
    browser (``?page=foo`` shouldn't crash the view). ``default`` may be
    ``None`` when the caller wants to distinguish "valid integer" from
    "non-numeric input".
    """
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _safe_float(value, default):
    """Return ``float(value)`` or ``default`` when conversion fails.

    Float counterpart of :func:`_safe_int` for browser-originated
    query-string parameters (``?min_rating=abc`` must not crash the
    view). ``default`` may be ``None`` when the caller wants to
    distinguish "valid number" from "non-numeric input".
    """
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


# 通識 / 共同科 appear as department strings on real offering rows, but
# in the filter UI they belong to the 類型 dropdown — exclude them from
# the 系所 list so the same concept isn't offered twice.
_TYPE_DEPARTMENTS = ("通識", "共同科")

# Domain category labels keyed by the ``?category=`` query values. The
# extra ``common`` value maps to the 共同科 offering-department instead
# (real catalog rows mark 共同科 as a department, not a category).
_CATEGORY_PARAM_LABELS = {
    "required": "必修",
    "elective": "選修",
    "ge": "通識",
}

_SCHOOL_LABELS = {
    "ntnu": "台師大",
    "ntu": "台大",
    "ntust": "台科大",
}

# NTNU's catalog carries 台大系統 cross-registration entries as 校際
# departments on otherwise school="ntnu" rows (e.g. 校際臺大（學）,
# 校際臺科大（碩）). The 學校 dropdown surfaces them as virtual options
# so a student doesn't have to know the 校際 naming convention.
_CROSS_SCHOOL_OPTIONS = (
    ("cross-ntu", "台大（跨校）", "校際臺大"),
    ("cross-ntust", "台科大（跨校）", "校際臺科大"),
)


def _cross_school_departments(prefix: str) -> frozenset[str]:
    """All offering departments under one 校際 prefix (e.g. 校際臺大（學/碩/博）)."""
    return frozenset(
        CourseOffering.objects
        .filter(department__startswith=prefix)
        .values_list("department", flat=True)
        .distinct()
    )


def _department_options(selected: str | None) -> list[dict]:
    """All distinct offering departments, busiest first, for the 系所 select.

    Real-world department strings on the catalog look like ``CSIE``,
    ``資工系``, ``普通體育`` — they don't match the legacy ``cs / general
    / math`` keys that used to be hardcoded, so the list is read live
    from ``CourseOffering``.
    """
    counts = (
        CourseOffering.objects
        .exclude(department="")
        .exclude(department__in=_TYPE_DEPARTMENTS)
        .values("department")
        .annotate(n=Count("id"))
        .order_by("-n")
    )
    options = [
        {
            "value": row["department"],
            "label": row["department"],
            "selected": selected == row["department"],
        }
        for row in counts
    ]
    # An active filter value missing from the live list (stale URL) is
    # still surfaced so the select reflects the actual filter state.
    if selected and not any(opt["selected"] for opt in options):
        options.append({"value": selected, "label": selected, "selected": True})
    return options


def _credit_options(selected: str | None) -> list[dict]:
    """Distinct credit values present in the catalog, ascending."""
    values = (
        CourseRecord.objects
        .order_by("credits")
        .values_list("credits", flat=True)
        .distinct()
    )
    return [
        {
            "value": str(v),
            "label": f"{v} 學分",
            "selected": selected == str(v),
        }
        for v in values
    ]


def _school_options(selected: str | None) -> list[dict]:
    """Schools available for filtering.

    Real ``CourseRecord.school`` partitions come first; the 校際 virtual
    options follow whenever cross-registration departments exist in the
    offering table, so 台大/台科大 are selectable even though their rows
    sit under school="ntnu".
    """
    values = (
        CourseRecord.objects
        .order_by("school")
        .values_list("school", flat=True)
        .distinct()
    )
    options = [
        {
            "value": v,
            "label": _SCHOOL_LABELS.get(v, v),
            "selected": selected == v,
        }
        for v in values
    ]
    for value, label, prefix in _CROSS_SCHOOL_OPTIONS:
        if _cross_school_departments(prefix):
            options.append({
                "value": value,
                "label": label,
                "selected": selected == value,
            })
    return options


def _filter_by_course_type(courses, value: str):
    """類型 filter: 必修 / 選修 / 通識 via the domain category, 共同科 via
    the offering-department index (see ``_CATEGORY_PARAM_LABELS``).
    Unknown values pass everything through."""
    if value == "common":
        return _filter_by_department(courses, "共同科")
    label = _CATEGORY_PARAM_LABELS.get(value)
    if label is None:
        return courses
    return [c for c in courses if c.category_label() == label]


def apply_catalog_filters(courses, params: dict, course_stats: dict):
    """Shared view-level filter chain for catalog course lists.

    Applies the dropdown filters (系所/類型/學分/評分/A+ 率/負擔/學校)
    used by UC-1 search and the planner batch-add page. ``params``
    carries raw GET strings; blank/missing values are no-ops. The
    rating / A+ / workload filters are inclusive-on-unknown (see the
    individual helpers) because most catalog rows carry no review or
    grade data.
    """
    results = courses
    if params.get("department"):
        results = _filter_by_department(results, params["department"])
    if params.get("category"):
        results = _filter_by_course_type(results, params["category"])
    if params.get("school"):
        results = _filter_by_school(results, params["school"])
    if params.get("credits"):
        target_credits = _safe_int(params["credits"], None)
        if target_credits is not None:
            results = [c for c in results if c.credits == target_credits]

    rating_threshold = (
        _safe_float(params["min_rating"], 0.0)
        if params.get("min_rating") else 0.0
    )
    if rating_threshold > 0:
        results = _filter_by_rating_inclusive(
            results, rating_threshold, course_stats,
        )

    aplus_threshold = _safe_float(params.get("min_a_plus_pct"), None)
    if aplus_threshold is not None and aplus_threshold > 0:
        results = _filter_by_aplus_inclusive(
            results, aplus_threshold, course_stats,
        )

    workload_threshold = _safe_float(params.get("max_workload"), None)
    if workload_threshold is not None:
        results = _filter_by_workload_inclusive(
            results, workload_threshold, course_stats,
        )
    return results


def build_filter_selects(params: dict) -> list[dict]:
    """Dropdown configs for the shared 篩選 row (see _course_filters.html).

    ``params`` carries the raw GET strings keyed by parameter name so
    the active option can be marked selected. Department / credit /
    school options derive from the live catalog.
    """
    def _static_options(pairs, selected_raw):
        selected_value = (selected_raw or "").strip()
        return [
            {
                "value": value,
                "label": label,
                "selected": selected_value == value,
            }
            for value, label in pairs
        ]

    return [
        {
            "name": "department",
            "label": "系所",
            "options": _department_options(params.get("department")),
        },
        {
            "name": "category",
            "label": "類型",
            "options": _static_options(
                [
                    ("ge", "通識"),
                    ("common", "共同科"),
                    ("required", "必修"),
                    ("elective", "選修"),
                ],
                params.get("category"),
            ),
        },
        {
            "name": "credits",
            "label": "學分",
            "options": _credit_options(params.get("credits")),
        },
        {
            "name": "min_rating",
            "label": "評分",
            "options": _static_options(
                [
                    ("4.5", "≥ 4.5"),
                    ("4.0", "≥ 4.0"),
                    ("3.5", "≥ 3.5"),
                    ("3.0", "≥ 3.0"),
                ],
                params.get("min_rating"),
            ),
        },
        {
            "name": "min_a_plus_pct",
            "label": "A+ 率",
            "options": _static_options(
                [
                    ("50", "≥ 50%"),
                    ("30", "≥ 30%"),
                    ("10", "≥ 10%"),
                ],
                params.get("min_a_plus_pct"),
            ),
        },
        {
            "name": "max_workload",
            "label": "負擔",
            "options": _static_options(
                [
                    ("2.5", "≤ 2.5"),
                    ("3.5", "≤ 3.5"),
                    ("4.5", "≤ 4.5"),
                ],
                params.get("max_workload"),
            ),
        },
        {
            "name": "school",
            "label": "學校",
            "options": _school_options(params.get("school")),
        },
    ]


def _filter_by_school(courses, school: str):
    """學校 filter.

    ``cross-ntu`` / ``cross-ntust`` match the 校際 offering departments;
    a real partition value (e.g. ``ntnu``) matches the
    ``CourseRecord.school`` column AND excludes 校際 rows so 台師大 means
    NTNU's own courses, not the cross-registration mirror entries.
    Domain course objects don't carry school, so partitions resolve
    through a code → school lookup.
    """
    cross_prefix = {
        value: prefix for value, _label, prefix in _CROSS_SCHOOL_OPTIONS
    }.get(school)
    offering_index = _offering_departments_index()

    if cross_prefix is not None:
        wanted = _cross_school_departments(cross_prefix)
        return [
            c for c in courses
            if offering_index.get(c.code, frozenset()) & wanted
        ]

    all_cross: set[str] = set()
    for _value, _label, prefix in _CROSS_SCHOOL_OPTIONS:
        all_cross |= _cross_school_departments(prefix)
    index = dict(CourseRecord.objects.values_list("code", "school"))
    return [
        c for c in courses
        if index.get(c.code, "ntnu") == school
        and not (offering_index.get(c.code, frozenset()) & all_cross)
    ]


def _offering_departments_index() -> dict[str, frozenset[str]]:
    """Return ``{course_code: {dept, ...}}`` from the live offering table.

    Built fresh on each call — cheap because ``CourseOffering`` has at
    most a few hundred-thousand rows and the view only invokes this
    when ``?department=`` is set. We avoid a process-level cache so
    test isolation and real-time catalog updates both work.
    """
    rows = CourseOffering.objects.exclude(department="").values_list(
        "course_code", "department",
    )
    cache: dict[str, set[str]] = {}
    for code, dept in rows:
        cache.setdefault(code, set()).add(dept)
    return {k: frozenset(v) for k, v in cache.items()}


def _filter_by_department(courses, target_department: str):
    """Return only courses whose teacher / offering dept matches.

    Real catalog data stores department on ``CourseOffering.department``,
    but the domain ``Course`` only carries the teacher's home dept. We
    accept either a teacher-dept match or a ``CourseOffering`` join,
    since one course may have multiple offerings across terms but the
    teacher home-dept is a reasonable proxy when offerings are missing.
    """
    offering_index = _offering_departments_index()
    result = []
    for c in courses:
        teacher_dept = ""
        if c.teacher is not None:
            teacher_dept = (c.teacher.department or "").strip()
        if teacher_dept and teacher_dept == target_department:
            result.append(c)
            continue
        if target_department in offering_index.get(c.code, frozenset()):
            result.append(c)
    return result


def _filter_by_rating_inclusive(courses, min_rating: float, course_stats: dict):
    """Inclusive rating filter — keep unreviewed courses.

    Ratings come from the per-course review aggregates in
    ``_annotated_courses_with_stats`` (the domain ``get_avg_rating()``
    is a 0.0 stub, so reading it here made the chip a no-op: everything
    looked "unrated" and passed). ``None`` = no review yet = unknown,
    pass through; a real average must clear the threshold.
    """
    result = []
    for c in courses:
        rating = course_stats.get(c.code, {}).get("avg_rating")
        if rating is None or rating >= min_rating:
            result.append(c)
    return result


def _filter_by_aplus_inclusive(results, threshold: float, course_stats: dict):
    """Inclusive A+-rate filter — keep courses without grade data.

    Mirrors :func:`_filter_by_rating_inclusive`: most catalog rows have
    no ``GradeDistributionRecord`` yet, so a strict ``>=`` cutoff (the
    legacy ``GradeDistFilter`` strategy, which always read 0 from the
    domain object anyway) emptied the result set. Courses with grade
    data must clear the threshold; courses without any pass through.
    """
    result = []
    for c in results:
        a_plus = course_stats.get(c.code, {}).get("a_plus_pct")
        if a_plus is None or a_plus >= threshold:
            result.append(c)
    return result


def _filter_by_workload_inclusive(results, threshold: float, course_stats: dict):
    """Inclusive workload filter — keep courses without review data.

    ``avg_workload`` is the mean review workload (1..5) from
    :func:`_annotated_courses_with_stats`; ``None`` means nobody has
    scored the dimension yet, and those courses pass through rather
    than being filtered into an empty page.
    """
    result = []
    for c in results:
        workload = course_stats.get(c.code, {}).get("avg_workload")
        if workload is None or workload <= threshold:
            result.append(c)
    return result


def _filter_by_sweetness_inclusive(results, threshold: float, course_stats: dict):
    """Inclusive grading-sweetness filter — keep courses without review data.

    ``avg_grading`` is the mean ``ReviewRecord.grading_sweetness`` (1..5)
    from :func:`_annotated_courses_with_stats`, which already excludes
    moderated (``is_hidden``) reviews. The NL parser emits a 1..5
    ``grading_sweetness_min`` threshold (甜 → 4.0), so this compares on
    the same scale — no A+-rate proxy conversion.

    The old NL path fed ``grading_sweetness_min`` into the domain
    ``GradingSweetnessFilter``, which read the ``get_grade_dist()`` stub
    (always 0) and let every course ride through — the 甜度下限 chip was a
    no-op. Reading the real per-course aggregate here makes it actually
    filter, matching how rating / A+ / workload already route around the
    stubbed domain strategies. ``None`` = no review scored the dimension =
    unknown, passes through (same convention as the sibling filters).
    """
    result = []
    for c in results:
        sweetness = course_stats.get(c.code, {}).get("avg_grading")
        if sweetness is None or sweetness >= threshold:
            result.append(c)
    return result


_SORT_LABELS: dict[str, str] = {
    "rating": "綜合評分 ↓",
    "enrolled": "修課人數 ↓",
    "aplus": "A+ 率 ↓",
    "code": "課號 ↑",
}


def _q_filter(courses, query: str):
    """Case-insensitive substring match across name / code / teacher fields.

    Composes with the chip / grid / rating filters by being applied
    BEFORE them — the user expects "資料結構" to narrow the catalog
    down to a few rows that subsequent filters can refine.
    """
    needle = query.strip().lower()
    if not needle:
        return list(courses)
    matched = []
    for c in courses:
        teacher_name = (c.teacher.name if c.teacher else "") or ""
        teacher_dept = (c.teacher.department if c.teacher else "") or ""
        haystack = " ".join([
            (c.name or "").lower(),
            (c.code or "").lower(),
            teacher_name.lower(),
            teacher_dept.lower(),
        ])
        if needle in haystack:
            matched.append(c)
    return matched


def _sort_results(courses, sort_key: str, stats: dict) -> list:
    """Apply the user-selected sort to the filtered result list.

    ``stats`` is the per-code ``{capacity, enrolled}`` dict produced by
    :func:`_annotated_courses_with_stats`. Sort happens before pagination
    so the order is stable across pages.

    Defaults to descending rating; falls back to descending rating for
    any unrecognised key so a stale bookmark doesn't 500.
    """
    if sort_key == "enrolled":
        return sorted(
            courses,
            key=lambda c: -stats.get(c.code, {}).get("enrolled", 0),
        )
    if sort_key == "aplus":
        # The domain ``get_grade_dist()`` hook always reports 0 (no
        # data injected at conversion), so read the real per-course
        # A+ rate from the stats dict instead. Courses without grade
        # data sort last.
        return sorted(
            courses,
            key=lambda c: -(stats.get(c.code, {}).get("a_plus_pct") or 0),
        )
    if sort_key == "code":
        return sorted(courses, key=lambda c: c.code or "")
    # Default: rating descending — real review averages from the stats
    # dict (the domain ``get_avg_rating()`` stub is always 0.0, which
    # made this sort a no-op). Unreviewed courses sort last.
    return sorted(
        courses,
        key=lambda c: -(stats.get(c.code, {}).get("avg_rating") or 0.0),
    )


# One-shot banner params appended by CandidateAddView's redirect. They
# describe a single add result, so they must not leak into the next
# candidate POST's ``next`` URL or into pagination links — otherwise the
# banner sticks across page changes and repeat adds.
_CANDIDATE_BANNER_KEYS: tuple[str, ...] = ("candidate_added", "candidate_error")


def _path_without_banner_params(request: HttpRequest) -> str:
    """Current path + query string minus the candidate banner params."""
    params = request.GET.copy()
    for key in _CANDIDATE_BANNER_KEYS:
        params.pop(key, None)
    query = params.urlencode()
    return f"{request.path}?{query}" if query else request.path


class SearchView(BaseCourseView):
    """UC-1: course search with TimeSlot Grid + filters."""
    template_name = "courses/search.html"

    def get_context_data(self, **kwargs):
        """Build search results context.

        Flow:
        1. Fetch all courses from DB
        2. Convert ORM → domain objects
        3. Extract filter params from request.GET
        4. Build strategies list based on params
        5. Create SearchContext, run SearchFacade
        6. Apply department / rating filters at the view layer (see
           ``_filter_by_department`` / ``_filter_by_rating_inclusive``
           for why these can't go through the legacy domain filters)
        7. Paginate, build cards for the current page only
        """
        context = super().get_context_data(**kwargs)

        # STEP 1: Fetch all courses + per-course enrollment stats.
        all_courses, course_stats = _annotated_courses_with_stats()

        # STEP 2: Resolve the logged-in student into a domain object.
        student_domain_obj = self._get_student_domain()

        # STEP 3: Extract filter params from request.GET.
        q = self.request.GET.get('q', '').strip()
        min_rating = self.request.GET.get('min_rating')
        min_a_plus_pct = self.request.GET.get('min_a_plus_pct')
        selected_department = self.request.GET.get('department')
        selected_credits = self.request.GET.get('credits')
        selected_category = self.request.GET.get('category')
        selected_school = self.request.GET.get('school')
        max_workload = self.request.GET.get('max_workload')
        sort_key = self.request.GET.get('sort', 'rating')
        if sort_key not in _SORT_LABELS:
            sort_key = 'rating'

        # Parse time slot grid selection from request (format: "1_3,2_5").
        selected_slots_str = self.request.GET.get('selected_slots', '')
        selected_slots = []

        # Build the period-code → period-int map for the viewer's
        # school. Resolved from the authenticated StudentRecord; anon
        # viewers and missing data both fall back to NTNU because the
        # grid template they see is the NTNU layout.
        viewer_school = _viewer_school(self.request)
        period_map = _period_to_int_for(viewer_school)

        if selected_slots_str:
            for slot_pair in selected_slots_str.split(','):
                if '_' in slot_pair:
                    try:
                        day_str, p_code = slot_pair.split('_')
                        day = int(day_str)

                        # Handle potential 0-indexed day from frontend (Sun=0..Sat=6)
                        # Back-end expects Mon=1..Sun=7, but we'll stick to logic
                        # in apps/courses/views.py which assumes day + 1.
                        period = period_map.get(p_code.upper())

                        if period:
                            selected_slots.append(
                                TimeSlot(
                                    day=day + 1,
                                    period=period,
                                    school=viewer_school,
                                    period_code=p_code.upper(),
                                )
                            )
                    except (ValueError, TypeError):
                        continue

        # STEP 4: Build strategies for the filters that work today.
        # The legacy DepartmentFilter / RatingFilter / GradeDistFilter
        # strategies have known bugs (wrong dept codes; strict cutoffs
        # that empty the catalog because the domain objects carry no
        # rating / grade data) so we route those filters around them
        # and apply inclusive view-layer variants below.
        strategies = []

        if self.request.GET.get('no_conflict'):
            strategies.append(ConflictFilter())

        if selected_slots:
            strategies.append(TimeSlotGridFilter())

        if selected_credits:
            strategies.append(CreditsFilter())

        # STEP 5: Build extras dict for SearchContext
        extras = {
            'selected_slots': selected_slots,
            'credits': selected_credits,
        }

        search_context = SearchContext(
            student=student_domain_obj,
            extras=extras,
        )

        # STEP 5a: Free-text query narrows the catalog FIRST so the
        # chip / grid / rating filters compose on top of the keyword
        # subset. Empty ``q`` is a no-op pass-through.
        course_pool = _q_filter(all_courses, q) if q else all_courses

        facade = SearchFacade(strategies=strategies)
        results = facade.search(course_pool, search_context)

        # STEP 6: Department / rating / A+ / workload filters live here,
        # not in the strategy chain. ``DepartmentFilter`` only knows the
        # legacy ``cs / math / general`` codes; real catalog data uses
        # ``CSIE / 通識 / ...`` strings. The rating / A+ / workload
        # filters are inclusive-on-unknown because most catalog rows
        # carry no review or grade data yet — a strict cutoff would
        # return an empty page for every chip.
        results = apply_catalog_filters(
            results,
            {
                "department": selected_department,
                "category": selected_category,
                "school": selected_school,
                # credits is intentionally absent — UC-1 routes it
                # through the CreditsFilter strategy above.
                "min_rating": min_rating,
                "min_a_plus_pct": min_a_plus_pct,
                "max_workload": max_workload,
            },
            course_stats,
        )

        # STEP 6a: Sort the filtered list before pagination so the
        # ordering is stable across pages.
        results = _sort_results(results, sort_key, course_stats)

        # STEP 7: Paginate the filtered result list. Build cards only
        # for the current page so the response stays small even when
        # 13k+ courses match.
        raw_page_param = self.request.GET.get('page')
        page_number = _safe_int(raw_page_param, 1)
        paginator = Paginator(results, SEARCH_PAGE_SIZE)
        page_obj = paginator.get_page(page_number)
        # `get_page` silently clamps out-of-range numbers; surface that
        # to the user so they're not confused about why ?page=999
        # landed them on a different number.
        page_clamped = (
            raw_page_param not in (None, "")
            and (
                _safe_int(raw_page_param, None) is None
                or page_obj.number != page_number
            )
        )

        results_cards = [
            course_to_card_dict(course, **course_stats.get(course.code, {}))
            for course in page_obj.object_list
        ]

        # Preserve filter query-string across page links so the user
        # doesn't lose filters when paging — but drop the one-shot
        # candidate banner params so a banner doesn't follow the user
        # from page to page.
        query_params = self.request.GET.copy()
        query_params.pop('page', None)
        for banner_key in _CANDIDATE_BANNER_KEYS:
            query_params.pop(banner_key, None)
        querystring = query_params.urlencode()

        context['results'] = list(page_obj.object_list)  # Domain objects for tests
        context['results_cards'] = results_cards
        context['total_count'] = paginator.count
        context['total_courses'] = len(all_courses)
        context['filtered_out'] = len(all_courses) - paginator.count
        context['page_obj'] = page_obj
        context['paginator'] = paginator
        context['page_querystring'] = querystring
        context['page_clamped'] = page_clamped
        # ``next`` target for the per-card 加入候選 POST forms: the
        # current URL minus the banner params, so a repeat add doesn't
        # re-embed the previous redirect's candidate_added/-_error.
        context['candidate_next'] = _path_without_banner_params(self.request)
        context['student'] = student_domain_obj
        context['q'] = q
        context['sort_key'] = sort_key
        context['sort_label'] = _SORT_LABELS[sort_key]
        context['sort_options'] = [
            {'value': key, 'label': label, 'selected': key == sort_key}
            for key, label in _SORT_LABELS.items()
        ]

        # Pass enrolled courses to template (both domain objects and JSON)
        enrolled_list = student_domain_obj.enrolled_courses if student_domain_obj else []
        context['enrolled_courses'] = enrolled_list
        context['enrolled_courses_json'] = safe_json_for_script(
            [course_to_dict(c) for c in enrolled_list],
            cls=DjangoJSONEncoder
        )

        # Shared dropdown filter row (also used by the planner
        # batch-add page) — see build_filter_selects.
        context['filter_selects'] = build_filter_selects({
            'department': selected_department,
            'category': selected_category,
            'credits': selected_credits,
            'min_rating': min_rating,
            'min_a_plus_pct': min_a_plus_pct,
            'max_workload': max_workload,
            'school': selected_school,
        })

        return context


def _ml_search_enabled() -> bool:
    """Return whether the KeyBERT-backed NL pipeline should run.

    Gated behind ``DJANGO_ENABLE_ML_SEARCH`` so the production Railway
    worker doesn't try to download a 400 MB HuggingFace model inside a
    gunicorn request and hit the 30 s timeout. Default off.
    """
    return os.environ.get("DJANGO_ENABLE_ML_SEARCH", "").lower() in (
        "1", "true", "yes", "on",
    )


def _nl_provider() -> str:
    """Read the configured NL parsing strategy from the environment.

    Recognised values: ``rules`` / ``llm`` / ``hybrid`` / ``none``.
    Defaults to ``hybrid`` in prod so the rule-based path covers the
    common queries and the LLM picks up the long tail. Tests set
    ``DJANGO_NL_PROVIDER=rules`` so they never hit the network.
    """
    value = os.environ.get("DJANGO_NL_PROVIDER", "").strip().lower()
    if value in {"rules", "llm", "hybrid", "none"}:
        return value
    return "hybrid"


def _live_dept_resolver(alias: str) -> list[str]:
    """Map a Chinese department alias to canonical strings present in DB.

    Reads distinct ``CourseOffering.department`` values and returns
    only those that match the alias's static synonyms. This way the
    parser's department output is guaranteed to filter to a non-empty
    set when the alias matches at least one real catalog entry.
    """
    candidates = RuleBasedNLParser.DEPT_ALIASES.get(alias, ())
    if not candidates:
        return []
    live = set(
        CourseOffering.objects
        .exclude(department="")
        .values_list("department", flat=True)
        .distinct(),
    )
    return [c for c in candidates if c in live]


def _anthropic_raw_call(system: str, prompt: str, max_tokens: int = 400) -> str:
    """Forward ``prompt`` to Claude Haiku with ``system`` and return raw text.

    Imports the SDK lazily so envs without ``anthropic`` installed (or
    without ``ANTHROPIC_API_KEY`` set) still load the view module. The
    callers catch any exception this raises and fall back gracefully.
    """
    import anthropic  # noqa: PLC0415 — lazy import keeps optional dep optional

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise RuntimeError("ANTHROPIC_API_KEY is not set")
    client = anthropic.Anthropic(api_key=api_key)
    msg = client.messages.create(
        model="claude-haiku-4-5",
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": prompt}],
    )
    # The SDK returns a list of content blocks; both system prompts ask
    # for JSON-only so we read the first block's text.
    if not msg.content:
        return ""
    block = msg.content[0]
    text = getattr(block, "text", "")
    return text or ""


def _anthropic_call(prompt: str) -> str:
    """NL-parser call — Claude Haiku with the parser system prompt."""
    return _anthropic_raw_call(AnthropicLLMParser.SYSTEM_PROMPT, prompt)


def _anthropic_rerank_call(prompt: str) -> str:
    """Reranker call — Claude Haiku with the reranker system prompt."""
    from domain.search.reranker import RERANK_SYSTEM_PROMPT

    return _anthropic_raw_call(RERANK_SYSTEM_PROMPT, prompt, max_tokens=300)


class _LLMCallTracker:
    """Wraps ``_anthropic_call`` so the view can see whether the LLM
    actually fired this request, and gate the call on the throttle.

    The dispatcher calls into ``self.invoke`` instead of the raw
    ``_anthropic_call``. We check the throttle first; if the request
    is over quota we raise so the dispatcher catches and falls back
    to the rule result.  On success we record one unit against the
    counters AFTER the API returns, so a network failure doesn't burn
    quota.
    """

    def __init__(self, request):
        self.request = request
        self.was_called = False
        self.was_throttled = False
        self.throttle_reason = ""
        self.throttle_used = 0
        self.throttle_limit = 0

    def invoke(self, prompt: str) -> str:
        decision = llm_throttle.check(self.request)
        if not decision.allowed:
            self.was_throttled = True
            self.throttle_reason = decision.reason
            self.throttle_used = decision.used
            self.throttle_limit = decision.limit
            raise RuntimeError(
                f"NL LLM call throttled: {decision.reason} "
                f"({decision.used}/{decision.limit})"
            )
        result = _anthropic_call(prompt)
        self.was_called = True
        llm_throttle.record(self.request)
        return result


def _build_dispatcher(
    tracker: _LLMCallTracker | None = None,
    provider_override: str | None = None,
) -> NLQueryDispatcher:
    """Construct a configured :class:`NLQueryDispatcher` for the current env.

    The LLM parser is wired in only when the provider asks for it AND
    the ``anthropic`` package is importable AND ``ANTHROPIC_API_KEY``
    is set. Missing any of those three silently degrades to the
    rule-based path — the endpoint must never 500 just because the
    optional LLM is offline.

    Pass a :class:`_LLMCallTracker` to gate calls on the throttle and
    surface which path actually ran. Omitting it (e.g. in tests) uses
    the raw ``_anthropic_call`` with no throttling and no tracking.

    ``provider_override`` swaps the env-configured provider for this
    one request — the 強制模型解析 checkbox passes ``"llm"`` so the
    dispatcher skips the rule-sufficiency check and goes straight to
    the model (rule fallback on API failure still applies).
    """
    provider = provider_override or _nl_provider()
    rule_parser = RuleBasedNLParser(dept_resolver=_live_dept_resolver)
    llm_parser: AnthropicLLMParser | None = None
    if provider in {"llm", "hybrid"} and _llm_available():
        call_fn = tracker.invoke if tracker is not None else _anthropic_call
        llm_parser = AnthropicLLMParser(anthropic_call=call_fn)
    return NLQueryDispatcher(
        provider=provider,  # type: ignore[arg-type]
        rule_parser=rule_parser,
        llm_parser=llm_parser,
    )


def _llm_available() -> bool:
    """Return True iff the ``anthropic`` SDK is installed and the key is set."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return False
    try:
        import importlib

        importlib.import_module("anthropic")
    except ImportError:
        return False
    return True


def _parsed_to_extras(parsed: ParsedQuery) -> dict:
    """Convert a :class:`ParsedQuery` into ``SearchContext.extras`` keys.

    Only writes keys for fields that are actually populated so each
    filter strategy's "missing = pass through" semantics keep working.
    """
    extras: dict = {}
    if parsed.days:
        extras["days"] = parsed.days
    if parsed.free_days:
        extras["free_days"] = parsed.free_days
    if parsed.period_range is not None:
        extras["period_range"] = parsed.period_range
    if parsed.period_start is not None:
        extras["period_start"] = parsed.period_start
    if parsed.departments:
        extras["nl_departments"] = parsed.departments
        extras["nl_department_logic"] = parsed.department_logic
    if parsed.grading_sweetness_min is not None:
        extras["grading_sweetness_min"] = parsed.grading_sweetness_min
    if parsed.credits is not None:
        extras["credits"] = parsed.credits
    if parsed.rating_min is not None:
        extras["min_rating"] = parsed.rating_min
    if parsed.a_plus_min is not None:
        extras["min_a_plus_pct"] = parsed.a_plus_min
    if parsed.max_workload is not None:
        extras["max_workload"] = parsed.max_workload
    if parsed.no_conflict:
        extras["no_conflict"] = True
    if parsed.instructor:
        extras["instructor"] = parsed.instructor
    if parsed.subject_keywords:
        extras["subject_keywords"] = parsed.subject_keywords
    if parsed.keywords:
        extras["nl_keywords"] = parsed.keywords
    return extras


_DAY_NAME: dict[int, str] = {
    1: "週一", 2: "週二", 3: "週三", 4: "週四",
    5: "週五", 6: "週六", 7: "週日",
}

# Internal parsed-filter key → user-facing Chinese chip label. Keys
# missing from this map (e.g. ``department_logic``) are engine
# internals and stay off the page entirely.
_PARSED_FILTER_LABELS: dict[str, str] = {
    "days": "上課日",
    "free_days": "排除日",
    "period_range": "節次",
    "period_start": "節次",
    "credits": "學分",
    "rating_min": "評分下限",
    "min_rating": "評分下限",  # legacy KeyBERT extras key
    "a_plus_min": "A+ 率下限",
    "min_a_plus_pct": "A+ 率下限",  # legacy KeyBERT extras key
    "max_workload": "負擔上限",
    "departments": "系所",
    "instructor": "教師",
    "subject_keywords": "科目關鍵字",
    "grading_sweetness_min": "甜度下限",
    "no_conflict": "不衝堂",
    "keywords": "關鍵字",
    "nl_keywords": "關鍵字",  # legacy KeyBERT extras key
    "category": "類型",
}

_CATEGORY_VALUE_LABELS: dict[str, str] = {
    "ge": "通識",
    "common": "共同科",
    "required": "必修",
    "elective": "選修",
}


def _format_parsed_filter_value(key: str, value) -> str:
    """Render one parsed-filter value as plain Chinese text.

    No Python repr leaks: tuples / lists are joined with the Chinese
    enumeration comma, weekday ints become 週一..週日, and booleans
    collapse to an empty string (the chip label alone reads naturally,
    e.g. 不衝堂).
    """
    if key in ("days", "free_days"):
        return "、".join(_DAY_NAME.get(d, f"週{d}") for d in value)
    if key == "period_range":
        start, end = value
        if start == end:
            return f"第 {_period_label(start)} 節"
        return f"第 {_period_label(start)}–{_period_label(end)} 節"
    if key == "period_start":
        return f"第 {_period_label(value)} 節"
    if key == "credits":
        return f"{value} 學分"
    if key == "category":
        return _CATEGORY_VALUE_LABELS.get(value, str(value))
    if key in ("a_plus_min", "min_a_plus_pct"):
        return f"{value:g}%"
    if isinstance(value, bool):
        return ""
    if isinstance(value, (list, tuple)):
        return "、".join(str(v) for v in value)
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def _parsed_filters_display(parsed_filters: dict) -> list[dict]:
    """Project the internal parsed-filter dict into human-readable chips.

    The NL template used to dump the raw dict (English keys plus Python
    repr like ``('程式',)``). Each known key maps to a Chinese label and
    a plain-text value; unknown keys are dropped so engine internals
    never reach the page. Returns ``[{"label": ..., "value": ...}]``.
    """
    chips: list[dict] = []
    for key, value in parsed_filters.items():
        label = _PARSED_FILTER_LABELS.get(key)
        if label is None:
            continue
        chips.append({
            "label": label,
            "value": _format_parsed_filter_value(key, value),
        })
    return chips


def _resolve_nl_departments(
    departments: tuple[str, ...],
) -> tuple[list[str], list[str]]:
    """Map NL-parsed department tokens onto live offering departments.

    The LLM emits fragments like 資工系 while the live catalog spells
    資工系（學）/ 資工系（碩）, so exact matching zeroed out the result
    set. A token resolves to every live department containing it (or
    contained by it). Unresolved tokens are returned separately so the
    caller demotes them to fuzzy keywords instead of dead-end hard
    filters.
    """
    if not departments:
        return [], []
    live = set(
        CourseOffering.objects.exclude(department="")
        .values_list("department", flat=True)
        .distinct()
    )
    resolved: list[str] = []
    unresolved: list[str] = []
    for token in departments:
        cleaned = token.strip()
        if not cleaned:
            continue
        hits = [d for d in live if cleaned in d or d in cleaned]
        if hits:
            resolved.extend(h for h in hits if h not in resolved)
        else:
            unresolved.append(cleaned)
    return resolved, unresolved


def _loosen_dept_token(token: str) -> str:
    """Strip the organizational suffix off an unresolved dept token.

    ``國際學院`` / ``心理系`` never appear verbatim in course names, but
    their stems (國際 / 心理) routinely do — fuzzy fallback passes match
    on the stem so a hallucinated department still narrows usefully.
    """
    for suffix in ("學系", "學院", "系", "所", "中心"):
        if token.endswith(suffix) and len(token) > len(suffix) + 1:
            return token[: -len(suffix)]
    return token


def _filter_by_departments_or(courses, departments: tuple[str, ...]):
    """Inclusive multi-dept filter: keep courses whose dept is any of ``departments``.

    Reuses the same offering-index logic as the single-dept filter,
    just with set membership instead of equality. Empty list passes
    everything through.
    """
    if not departments:
        return courses
    offering_index = _offering_departments_index()
    wanted = set(departments)
    result = []
    for c in courses:
        teacher_dept = ""
        if c.teacher is not None:
            teacher_dept = (c.teacher.department or "").strip()
        if teacher_dept and teacher_dept in wanted:
            result.append(c)
            continue
        if offering_index.get(c.code, frozenset()) & wanted:
            result.append(c)
    return result


def _keyword_group_match(courses, groups):
    """Synonym-group matching: ALL groups must hit, ANY synonym counts.

    Each group holds interchangeable phrasings of one concept (資安 /
    資訊安全 / 網路安全), so a colloquial query term reaches courses
    named with its full form while multiple concepts still all have to
    hold.
    """
    if not groups:
        return list(courses)
    lowered_groups = [
        [s.lower() for s in group if s] for group in groups
    ]
    lowered_groups = [g for g in lowered_groups if g]
    if not lowered_groups:
        return list(courses)
    matched = []
    for c in courses:
        haystack = " ".join([
            (c.name or "").lower(),
            (c.code or "").lower(),
            (c.teacher.name if c.teacher else "").lower(),
            (c.teacher.department if c.teacher else "").lower(),
        ])
        if all(
            any(synonym in haystack for synonym in group)
            for group in lowered_groups
        ):
            matched.append(c)
    return matched


def _bm25_query_tokens(parsed, keyword_groups) -> list[str]:
    """Textual phrases that drive BM25 ranking for an NL query."""
    tokens: list[str] = [
        synonym for group in keyword_groups for synonym in group
    ]
    tokens.extend(parsed.subject_keywords)
    if parsed.instructor:
        tokens.append(parsed.instructor)
    return tokens


def _keyword_match(courses, tokens, match_all: bool = False):
    """Filter ``courses`` by token presence in name / code / teacher fields.

    ``match_all=False`` keeps a course when ANY token matches — the
    loose rescue-pass semantics. ``match_all=True`` requires EVERY
    token: multi-keyword narrowing needs it because OR over short CJK
    tokens matched essentially the whole catalog (「紀」 hit 世紀 /
    十九世紀 in course names — tester report).
    """
    if not tokens:
        return list(courses)
    lowered = [t.lower() for t in tokens if t]
    if not lowered:
        return list(courses)
    matched = []
    for c in courses:
        haystack = " ".join([
            (c.name or "").lower(),
            (c.code or "").lower(),
            (c.teacher.name if c.teacher else "").lower(),
            (c.teacher.department if c.teacher else "").lower(),
        ])
        if match_all:
            ok = all(tok in haystack for tok in lowered)
        else:
            ok = any(tok in haystack for tok in lowered)
        if ok:
            matched.append(c)
    return matched


def _jieba_keyword_match(query: str, courses):
    """Lightweight fallback for ``NLSearchView`` when ML is disabled.

    Segments ``query`` with jieba and treats each non-trivial token as a
    keyword to match against course name / teacher name / course code.
    A course passes if any keyword appears in any of those fields.

    Imports ``jieba`` lazily so the heavy keybert / sentence-transformers
    / torch chain stays out of the request path. ``jieba`` is ~10 MB and
    fully Python — safe to load in a gunicorn worker.
    """
    if not query:
        return list(courses), []

    try:
        import jieba  # noqa: PLC0415 — lazy import
    except ImportError:
        # No jieba in this env — fall back to whitespace + naive split.
        tokens = [t for t in query.split() if t.strip()]
    else:
        tokens = [
            t.strip()
            for t in jieba.cut(query)
            if t.strip() and len(t.strip()) > 1
        ]

    if not tokens:
        # Single-character query — keep at least the literal substring.
        tokens = [query.strip()] if query.strip() else []

    if not tokens:
        return list(courses), []

    lowered = [t.lower() for t in tokens]
    matched = []
    for c in courses:
        haystack = " ".join([
            (c.name or "").lower(),
            (c.code or "").lower(),
            (c.teacher.name if c.teacher else "").lower(),
            (c.teacher.department if c.teacher else "").lower(),
        ])
        if any(tok in haystack for tok in lowered):
            matched.append(c)
    return matched, tokens


class NLSearchView(BaseCourseView):
    """UC-2: natural-language search via the hybrid rule / LLM dispatcher.

    Provider is chosen at request time from ``DJANGO_NL_PROVIDER``:

    - ``hybrid`` (default): rule-based first, LLM fallback when the
      rule pass extracts no structured filter. Recommended for prod.
    - ``rules``: rule-based only. No network calls — used by tests.
    - ``llm``: LLM only; falls back to rule on API failure.
    - ``none``: legacy jieba-only keyword match (PR #60 safety net).

    The legacy ``DJANGO_ENABLE_ML_SEARCH`` KeyBERT path is still
    available as a separate branch for back-compat with older demos.
    """

    template_name = "courses/search_nl.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        query = self.request.GET.get('q', '')

        student_domain_obj = self._get_student_domain()
        all_courses, course_stats = _annotated_courses_with_stats()

        search_context = SearchContext(
            student=student_domain_obj,
            extras={'query_string': query},
        )

        if _ml_search_enabled():
            # Legacy KeyBERT path. Kept for back-compat with the
            # demo environments that still want the heavy model.
            strategies = [
                NLQueryCommand(),
                DepartmentFilter(),
                CreditsFilter(),
                RatingFilter(),
                TimeSlotGridFilter(),
                CategoryFilter(),
            ]
            if self.request.GET.get('no_conflict'):
                strategies.insert(1, ConflictFilter())
            facade = SearchFacade(strategies=strategies)
            results = facade.search(all_courses, search_context)
            parsed_filters = dict(search_context.extras)
            parsed_filters.pop('query_string', None)
            context['nl_source'] = 'keybert_legacy'
        else:
            # New default: hybrid rule + LLM dispatcher. Returns a
            # ParsedQuery with structured filters; we project that
            # into SearchContext.extras and run the strategy chain.
            (
                results,
                parsed_filters,
                nl_source_info,
            ) = self._run_hybrid_pipeline(
                query=query,
                all_courses=all_courses,
                search_context=search_context,
                course_stats=course_stats,
            )
            context['nl_source'] = nl_source_info.get('source', 'rule')
            context['nl_throttle_reason'] = nl_source_info.get('reason', '')
            context['nl_throttle_used'] = nl_source_info.get('used', 0)
            context['nl_throttle_limit'] = nl_source_info.get('limit', 0)
            context['nl_relaxed'] = nl_source_info.get('relaxed', False)
            context['nl_reranked'] = nl_source_info.get('reranked', False)

        # Paginate so 16 MB responses become 200 KB responses.
        page_number = _safe_int(self.request.GET.get('page'), 1)
        paginator = Paginator(results, SEARCH_PAGE_SIZE)
        page_obj = paginator.get_page(page_number)

        query_params = self.request.GET.copy()
        query_params.pop('page', None)

        context['query'] = query
        context['results'] = list(page_obj.object_list)
        context['results_cards'] = [
            course_to_card_dict(c, **course_stats.get(c.code, {}))
            for c in page_obj.object_list
        ]
        context['total_count'] = paginator.count
        context['page_obj'] = page_obj
        context['paginator'] = paginator
        context['page_querystring'] = query_params.urlencode()
        context['parsed_filters'] = parsed_filters
        context['parsed_filters_display'] = _parsed_filters_display(parsed_filters)
        context['ml_search_enabled'] = _ml_search_enabled()
        context['nl_provider'] = _nl_provider()
        # B2 disclosure gate: only claim the query is sent to Anthropic
        # when the LLM path can actually fire — provider opts in AND the
        # SDK + API key are present. A rules-only deployment (or hybrid
        # with no key) never leaves the server, so no disclosure.
        context['nl_llm_active'] = (
            _nl_provider() in {"llm", "hybrid"} and _llm_available()
        )
        # 強制模型解析 is a signed-in-only control (see
        # ``_force_llm_requested``). Surface both "you may use it" and
        # "we dropped your request" so an anonymous visitor who typed
        # ``&force_llm=1`` isn't left wondering why nothing happened.
        force_llm_requested = bool(self.request.GET.get('force_llm'))
        force_llm_available = self.request.user.is_authenticated
        context['nl_force_llm'] = force_llm_requested and force_llm_available
        context['nl_force_llm_available'] = force_llm_available
        context['nl_force_llm_denied'] = (
            force_llm_requested and not force_llm_available
        )
        context['student'] = student_domain_obj
        # ``next`` target for the per-card 加入候選 POST forms (F27/F29a):
        # the current URL minus the banner params, same contract as
        # SearchView so a repeat add doesn't re-embed the last banner.
        context['candidate_next'] = _path_without_banner_params(self.request)

        return context

    def _force_llm_requested(self) -> bool:
        """Whether this request may skip the rule-sufficiency gate.

        ``force_llm`` exists to bypass the cost-saving gate, so every
        request carrying it spends one model call plus one rerank. The
        endpoint itself needs no login, which would let an anonymous
        client drain the shared hourly / daily budget and push every
        real student onto the regex fallback for the rest of the window.
        Restricting the flag to signed-in users ties that spend to an
        account without touching the ordinary anonymous search path.
        """
        if not self.request.GET.get("force_llm"):
            return False
        if not self.request.user.is_authenticated:
            logger.info(
                "Dropping force_llm from an anonymous request; the flag "
                "skips the rule-sufficiency gate and requires a login.",
            )
            return False
        return True

    def _run_hybrid_pipeline(
        self,
        *,
        query: str,
        all_courses: list,
        search_context: SearchContext,
        course_stats: dict | None = None,
    ) -> tuple[list, dict, dict]:
        """Run the rule + LLM dispatcher and apply the strategy chain.

        Steps:
        1. Build the configured dispatcher (env-driven).
        2. Parse the raw query into a :class:`ParsedQuery`.
        3. Project the parsed result into ``search_context.extras``
           so each filter strategy can pick up its key.
        4. Run the strategy chain (day, period range, credits,
           grading-sweetness, optional conflict).
        5. Layer the dept / keyword / A+ / workload filters at the view
           level — same pattern as :class:`SearchView`, where we keep
           dept matching in the view because the live
           ``CourseOffering.department`` strings don't fit the legacy
           strategy's static map, and the A+ / workload thresholds need
           the per-course stats dict (the domain objects carry no grade
           or review data).

        Returns ``(results, parsed_filters, source_info)`` where
        ``source_info`` carries the path actually taken so the UI can
        say "AI 模型解析" vs "規則引擎" honestly.
        """
        # Empty query — return everything (frontend treats this as
        # "show me the whole catalog" so the user can browse).
        if not query.strip():
            return list(all_courses), {}, {"source": "empty"}

        tracker = _LLMCallTracker(self.request)
        # 強制模型解析 checkbox: skip the rule-sufficiency gate and go
        # straight to the LLM. Only honoured when the configured
        # provider already enables the LLM path — a deliberate
        # rules-only deployment is not bypassable from the query
        # string. Throttle and rule-fallback-on-failure still apply.
        force_llm = (
            self._force_llm_requested()
            and _nl_provider() in {"llm", "hybrid"}
        )
        dispatcher = _build_dispatcher(
            tracker=tracker,
            provider_override="llm" if force_llm else None,
        )
        try:
            parsed: ParsedQuery = dispatcher.parse(query)
        except Exception:  # noqa: BLE001 — keep endpoint alive on any parser glitch
            # Fall back to an empty parse so the page still renders, but log
            # the traceback — a silently-failing NL parser is exactly the
            # kind of prod issue F19 flags as undiagnosable today.
            logger.warning("NL query parse failed; using empty ParsedQuery", exc_info=True)
            parsed = ParsedQuery()

        # Decide which path actually produced the parse.
        # - "llm": LLM was invoked and returned successfully
        # - "rule_high_confidence": LLM available but rule was sufficient
        # - "rule_throttled": LLM call was blocked by the per-IP / global cap
        # - "rule_unavailable": LLM not configured (no API key / SDK)
        # - "rule_only": provider is set to "rules" or "none"
        if tracker.was_called:
            source = "llm"
        elif tracker.was_throttled:
            source = "rule_throttled"
        elif dispatcher.llm_parser is None:
            source = "rule_unavailable" if _nl_provider() in {"llm", "hybrid"} else "rule_only"
        else:
            source = "rule_high_confidence"

        source_info = {
            "source": source,
            "reason": tracker.throttle_reason,
            "used": tracker.throttle_used,
            "limit": tracker.throttle_limit,
        }

        extras = _parsed_to_extras(parsed)
        # ConflictFilter consumes the student object plus an explicit
        # opt-in via ``no_conflict``. Honour either the rule-extracted
        # flag or the legacy ``?no_conflict=1`` query param.
        no_conflict_param = bool(self.request.GET.get("no_conflict"))
        wants_no_conflict = bool(extras.get("no_conflict")) or no_conflict_param

        search_context.extras.update(extras)

        strategies: list = []
        if wants_no_conflict:
            strategies.append(ConflictFilter())
        if parsed.days:
            strategies.append(DayFilter())
        if parsed.free_days:
            strategies.append(FreeDayFilter())
        if parsed.period_range is not None:
            strategies.append(PeriodRangeFilter())
        if parsed.period_start is not None:
            strategies.append(PeriodStartFilter())
        if parsed.credits is not None:
            strategies.append(CreditsFilter())
        # NB: grading-sweetness is NOT a strategy — the domain
        # GradingSweetnessFilter reads the 0-stub get_grade_dist() and never
        # filters. It runs at the view level below off the real
        # ReviewRecord.grading_sweetness aggregate instead.
        if parsed.instructor:
            strategies.append(InstructorFilter())
        if parsed.subject_keywords:
            strategies.append(SubjectKeywordFilter())

        facade = SearchFacade(strategies=strategies)
        results = facade.search(all_courses, search_context)

        # Dept filter lives outside the strategy chain — same reason as
        # the keyword-only SearchView path: live catalog uses CSIE /
        # 通識 / 共同科 strings that the legacy DepartmentFilter doesn't
        # understand. Parsed tokens first resolve against the live
        # offering departments (資工系 → 資工系（學）…); tokens that
        # resolve to nothing become fuzzy keywords for the zero-result
        # rescue pass instead of dead-end hard filters.
        unresolved_dept_tokens: list[str] = []
        if parsed.departments:
            resolved_depts, unresolved_dept_tokens = _resolve_nl_departments(
                parsed.departments,
            )
            if resolved_depts:
                results = _filter_by_departments_or(
                    results, tuple(resolved_depts),
                )
            elif unresolved_dept_tokens:
                # No live department matches the parsed tokens at all —
                # narrow by fuzzy text (suffix-stripped stems) instead
                # of either dead-ending or silently showing the whole
                # catalog under a 系所 chip.
                results = _keyword_match(
                    results,
                    [_loosen_dept_token(t) for t in unresolved_dept_tokens],
                )

        # Course-type bucket (通識/共同科/必修/選修) — the LLM maps type
        # intent here instead of pretending 通識 is a department.
        if parsed.category:
            results = _filter_by_course_type(results, parsed.category)

        # Rating / A+ rate / workload all filter at the view level,
        # sharing the inclusive-on-unknown helpers with
        # :class:`SearchView` so both entry points behave identically.
        # (The domain MinRatingFilter strategy read the 0.0
        # ``get_avg_rating()`` stub, so it never filtered anything;
        # parsed ``a_plus_min`` / ``max_workload`` were silently
        # dropped — no strategy consumed them.)
        stats = course_stats or {}
        if parsed.rating_min is not None:
            results = _filter_by_rating_inclusive(
                results, parsed.rating_min, stats,
            )
        if parsed.a_plus_min is not None:
            results = _filter_by_aplus_inclusive(
                results, parsed.a_plus_min, stats,
            )
        if parsed.max_workload is not None:
            results = _filter_by_workload_inclusive(
                results, parsed.max_workload, stats,
            )
        if parsed.grading_sweetness_min is not None:
            results = _filter_by_sweetness_inclusive(
                results, parsed.grading_sweetness_min, stats,
            )

        # Keyword narrowing. LLM keywords arrive as synonym groups
        # (prompt v4: 資安 → [資安, 資訊安全, 網路安全]); matching is
        # ALL-groups / ANY-synonym-within-a-group, so a colloquial term
        # reaches courses named with its full form. Rule-parser keywords
        # stay leftovers: they only narrow when no structured filter
        # matched (so "禮拜五早上" never literal-matches course names),
        # with the historical any-token semantics.
        keyword_groups = parsed.keyword_groups or tuple(
            (kw,) for kw in parsed.keywords
        )
        relaxed = False
        if keyword_groups:
            if source == "llm":
                narrowed = _keyword_group_match(results, keyword_groups)
                if not narrowed and len(keyword_groups) > 1:
                    # ALL-groups too strict — accept ANY group within
                    # the structured scope before flagging relaxation.
                    narrowed = _keyword_match(
                        results, [s for g in keyword_groups for s in g],
                    )
                if narrowed:
                    results = narrowed
                elif results and not parsed.is_empty():
                    # Structured filters (teacher / category / ...)
                    # found courses but no keyword hit inside that
                    # scope — keep the structured scope and flag the
                    # relaxation instead of dumping the user into a
                    # catalog-wide fuzzy pass.
                    relaxed = True
                else:
                    results = narrowed
            elif parsed.is_empty():
                results = _keyword_match(results, parsed.keywords)

        # Zero-result rescue: an over-constrained parse must not
        # dead-end the page (tester hit 找不到符合 on a perfectly
        # reasonable fuzzy query). Re-run a fuzzy keyword pass over the
        # WHOLE catalog with every textual token the parse produced;
        # the template tells the user the filters were relaxed.
        if not results and query.strip():
            fallback_tokens: list[str] = [
                *[synonym for group in keyword_groups for synonym in group],
                *parsed.subject_keywords,
                *[_loosen_dept_token(t) for t in unresolved_dept_tokens],
            ]
            if parsed.instructor:
                fallback_tokens.append(parsed.instructor)
            if fallback_tokens:
                # Try the strict group pass first; only fan out to the
                # loose ANY-token match when nothing satisfies every
                # concept, so the rescue list stays as relevant as it can.
                relaxed_results = (
                    _keyword_group_match(all_courses, keyword_groups)
                    if keyword_groups else []
                )
                if not relaxed_results:
                    relaxed_results = _keyword_match(
                        all_courses, fallback_tokens,
                    )
                if relaxed_results:
                    results = relaxed_results
                    relaxed = True
        source_info["relaxed"] = relaxed

        # BM25 relevance ranking — order what survived the filters by
        # how well it matches the textual part of the query, instead of
        # the arbitrary catalog order. Only applies when the parse
        # produced textual signals; a purely structured query (e.g.
        # "3 學分的課") keeps its stable ordering.
        rank_tokens = _bm25_query_tokens(parsed, keyword_groups)
        if rank_tokens and len(results) > 1:
            from apps.courses.services.ranking import rank_courses

            results = rank_courses(results, rank_tokens)

        # Optional LLM rerank — 強制模型解析 mode only, where the user
        # explicitly opted into model usage. Claude orders the top
        # candidates by judged relevance; any failure (throttle, API,
        # parse) silently keeps the BM25 order.
        reranked = False
        if (
            force_llm
            and dispatcher.llm_parser is not None
            and len(results) > 1
        ):
            reranked = self._try_llm_rerank(query, results)
        source_info["reranked"] = reranked

        parsed_filters: dict = {
            "days": list(parsed.days),
            "free_days": list(parsed.free_days),
            "period_range": parsed.period_range,
            "period_start": parsed.period_start,
            "departments": list(parsed.departments),
            "department_logic": parsed.department_logic,
            "grading_sweetness_min": parsed.grading_sweetness_min,
            "credits": parsed.credits,
            "rating_min": parsed.rating_min,
            "a_plus_min": parsed.a_plus_min,
            "max_workload": parsed.max_workload,
            "no_conflict": parsed.no_conflict,
            "instructor": parsed.instructor,
            "subject_keywords": list(parsed.subject_keywords),
            "keywords": list(parsed.keywords),
            "category": parsed.category,
        }
        # Strip empty / default entries so the template doesn't render
        # noise. ``get_context_data`` projects this dict through
        # ``_parsed_filters_display`` before it reaches the page.
        parsed_filters = {
            k: v for k, v in parsed_filters.items()
            if v not in (None, [], (), False)
        }
        return results, parsed_filters, source_info

    RERANK_CAP = 50

    def _try_llm_rerank(self, query: str, results: list) -> bool:
        """Reorder the top of ``results`` in place by Claude relevance.

        Shares the parser's rate-limit budget (one extra unit per
        rerank). Returns False — keeping the BM25 order — on quota,
        API, or response-parse failures; rerank is strictly
        best-effort.
        """
        from domain.search.reranker import LLMReranker

        decision = llm_throttle.check(self.request)
        if not decision.allowed:
            return False
        top = results[: self.RERANK_CAP]
        candidates = [
            f"{c.code} {c.name}"
            f" · {c.teacher.name if c.teacher else '—'}"
            f" · {c.category_label()}"
            for c in top
        ]
        try:
            order = LLMReranker(_anthropic_rerank_call).rerank(
                query, candidates,
            )
        except Exception:  # noqa: BLE001 — rerank must never 500 the page
            # Best-effort feature: keep the BM25 order, but do not swallow
            # the reason — a broken reranker must be diagnosable in prod.
            logger.warning("LLM rerank failed; keeping BM25 order", exc_info=True)
            return False
        llm_throttle.record(self.request)
        results[: self.RERANK_CAP] = [top[i] for i in order]
        return True
