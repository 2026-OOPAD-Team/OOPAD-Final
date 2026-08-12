"""ORM ↔ domain wiring for Group B+D+F views.

Owner: 黃以謙

Each helper builds a fresh domain object graph from the current ORM rows.
Views call these and pass the resulting domain objects into the matching
use-case logic (TimetablePlanner / SlotRecommender / EnrollmentSimulator).

Saved planner versions DO persist via ``TimetableVersionRecord`` —
candidate buckets and undo stacks remain in-memory only, but
``save_planner_versions`` / ``load_planner_versions`` provide the bridge
that UC-4 side-by-side compare, UC-5 undo across sessions, and UC-16
Calendar sync need.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction

from apps.core import semester as current_semester
from apps.core.models import CourseRecord, StudentCourseEnrollmentRecord, StudentRecord
from apps.core.services import course_records_to_domain
from apps.graduation.services import (
    load_student_bucket_overrides,
    load_student_identities,
    load_student_taken_credits,
)
from apps.planner.models import TimetableVersionRecord
from domain.core.student import Student
from domain.core.timeslot import TimeSlot
from domain.graduation.tracker import SimpleGraduationTracker
from domain.planner.timetable_planner import TimetablePlanner
from domain.planner.timetable_version import TimetableVersion
from domain.tools.enrollment_simulator import EnrollmentSimulator
from domain.tools.slot_recommender import SlotRecommender

if TYPE_CHECKING:
    from domain.core.course import BaseCourse


# Period range used by all empty-slot calculations. NTNU's timetable
# runs 15 periods/day (1..10 + A..E → 1..15) Mon–Fri.
# Pre-fix this was ``range(1, 8)`` which silently dropped UC-10
# recommendations for every slot after the early afternoon, so any
# free time the student had in the evening / A-D night slots got no
# suggestions.
_DAYS = range(1, 6)
_PERIODS = range(1, 16)


# The two statuses that mean "on the timetable right now". COMPLETED is
# history and DROPPED is a withdrawal, so neither belongs on a schedule.
ACTIVE_ENROLLMENT_STATUSES = (
    StudentCourseEnrollmentRecord.Status.PLANNED,
    StudentCourseEnrollmentRecord.Status.ENROLLED,
)


def active_enrollments(student_record: StudentRecord | None):
    """The student's CURRENT-TERM on-schedule enrollment rows.

    One definition of "the student's active schedule" for every reader:
    the home page's 本學期 stats, UC-10's occupied slots, UC-5's planner
    payload, UC-1's 不衝堂 filter, 批次加課 and UC-16's calendar export all
    go through this (directly or via ``_student_with_enrollments`` /
    ``active_course_codes``).

    The ``semester`` clause is the whole point. Without it a PLANNED row
    left behind by a term that ended months ago still counted as "on this
    term's schedule": the home page doubled 本學期學分, 空堂推薦 refused a
    slot that was genuinely free, 批次加課 hid a course the student was
    entitled to retake, and the ICS export anchored a two-year-old course
    on this term's week-1 Monday. It matters far more at rollover, when
    every student's whole previous timetable becomes a past term at once.

    Callers that legitimately read the full history (graduation credit
    accrual over COMPLETED rows, the 歷年學期 card) must NOT use this.

    Visitors and unsaved ``StudentRecord`` mocks have no PK and therefore
    no rows; they get an empty queryset rather than a crash.
    """
    if student_record is None or not student_record.pk:
        return StudentCourseEnrollmentRecord.objects.none()
    return StudentCourseEnrollmentRecord.objects.filter(
        student=student_record,
        semester=current_semester.CODE,
        status__in=ACTIVE_ENROLLMENT_STATUSES,
    )


def active_course_codes(student_record: StudentRecord | None) -> list[str]:
    """Course codes on the student's current-term schedule, ordered by code."""
    return list(
        active_enrollments(student_record)
        .order_by("course__code")
        .values_list("course__code", flat=True)
    )


def _student_with_enrollments(student_record: StudentRecord) -> Student:
    """Hydrate a domain Student with currently-on-schedule courses.

    "On schedule" is ``active_enrollments``: this term's PLANNED +
    ENROLLED rows, so conflict checks cover both confirmed courses and
    draft picks without dragging a finished term along.
    """
    enrolled_courses = course_records_to_domain(
        e.course
        for e in active_enrollments(student_record).select_related(
            "course__teacher",
        )
    )
    return Student(
        student_id=student_record.student_id,
        name=student_record.name,
        department=student_record.department,
        grade=student_record.grade,
        enrolled_courses=enrolled_courses,
    )


def candidate_pool_count(student_record: StudentRecord) -> int:
    """Number of distinct courses in the student's real candidate pool.

    F07-1: the candidate pool is the ``CandidatePoolRecord`` JSON list
    written by the 加入候選 endpoints, NOT the PLANNED enrollment rows.
    Counting PLANNED enrollments (the home page's previous behaviour)
    mislabeled the pool: a student with real candidates but no PLANNED row
    saw 「候選池為空」, and PLANNED rows created elsewhere inflated the
    number. Counts distinct course codes so 「N 門課」 reads as courses.
    """
    from apps.planner.models import CandidatePoolRecord

    if not student_record.pk:
        return 0
    record = (
        CandidatePoolRecord.objects.filter(student=student_record).first()
    )
    if record is None:
        return 0
    codes: set[str] = set()
    for entry in record.entries if isinstance(record.entries, list) else []:
        if not isinstance(entry, dict):
            continue
        code = str(entry.get("code") or "").strip()
        if code:
            codes.add(code)
    return len(codes)


def build_planner_for_student(student_record: StudentRecord) -> TimetablePlanner:
    """Build a TimetablePlanner pre-loaded with the student's identities.

    The planner has an empty candidate pool — caller is expected to populate
    it via add_candidate() based on whatever the user has clicked on.

    The ``SimpleGraduationTracker`` here gets the full course catalog so
    that UC-3 / UC-4 "would taking this version graduate me?" actually
    counts the version's credits. Callers that don't need that (the
    graduation dashboard / feasibility views, which always evaluate the
    empty version) can construct the tracker without ``course_lookup``.
    """
    student = _student_with_enrollments(student_record)
    course_lookup = {
        course.code: course
        for course in course_records_to_domain(
            CourseRecord.objects.select_related("teacher").all(),
        )
    }
    tracker = SimpleGraduationTracker(
        identities=load_student_identities(student_record),
        taken_credits=load_student_taken_credits(student_record),
        course_lookup=course_lookup,
        bucket_overrides=load_student_bucket_overrides(student_record),
    )
    return TimetablePlanner(student=student, tracker=tracker)


def graduation_impact_for_codes(
    student_record: StudentRecord,
    course_codes: list[str],
) -> dict:
    """Per-identity graduation deficit if the student took ``course_codes``.

    UC-4's spec dimension (d): each compared plan must show 各身分別畢業缺額影響.
    Reuses ``SimpleGraduationTracker.evaluate`` with a catalog lookup scoped
    to the plan's codes only — CompareView's payload was once bloated to
    2.5 MB by full-catalog walks, so never widen this query.
    """
    identities = load_student_identities(student_record)
    if not identities:
        return {"per_identity": {}, "available": False}
    lookup = {
        course.code: course
        for course in course_records_to_domain(
            CourseRecord.objects
            .filter(code__in=course_codes)
            .select_related("teacher"),
        )
    }
    tracker = SimpleGraduationTracker(
        identities=identities,
        taken_credits=load_student_taken_credits(student_record),
        course_lookup=lookup,
        bucket_overrides=load_student_bucket_overrides(student_record),
    )
    report = tracker.evaluate(
        TimetableVersion(version_id="compare", course_codes=tuple(course_codes)),
    )
    return {"per_identity": dict(report.per_identity), "available": True}


def list_all_courses() -> list[BaseCourse]:
    """Return all CourseRecord rows as domain BaseCourse objects."""
    return course_records_to_domain(
        CourseRecord.objects.select_related("teacher").all(),
    )


def empty_slots_for_student(student: Student) -> list[TimeSlot]:
    """Compute the timetable slots the student does *not* currently occupy.

    Uses the student's ``enrolled_courses`` (set by ``_student_with_enrollments``)
    as the "occupied" set. Returns slots in (day, period) row-major order.
    """
    occupied = {
        (slot.day, slot.period)
        for course in student.enrolled_courses
        for slot in course.timeslots
    }
    return [
        TimeSlot(day=day, period=period)
        for day in _DAYS
        for period in _PERIODS
        if (day, period) not in occupied
    ]


def slot_recommender_for_student(student: Student) -> SlotRecommender:
    """Construct a SlotRecommender with the full course catalog."""
    return SlotRecommender(course_catalog=list_all_courses())


def enrollment_simulator(
    course_codes: list[str] | None = None,
    *,
    exclude_student: StudentRecord | None = None,
) -> EnrollmentSimulator:
    """Construct an EnrollmentSimulator over current lottery demand.

    Until the team has real enrollment lottery data, this seeds the simulator
    from CourseRecord.capacity vs the number of PLANNED enrollment rows as a
    rough approximation of demand. It is an honest stopgap, not a precise
    forecast — replace with a real history table when one becomes available.

    F07-2 (self-feedback removal). Two rules keep a student's own actions
    from moving the odds they see:

    - The applicant denominator counts PLANNED rows ONLY, never ENROLLED.
      An ENROLLED row is 已選上 (already holds a seat), so counting it as an
      applicant is the self-reinforcing loop F07 flags: every 直接選課 (which
      writes ENROLLED) would inflate the very denominator that drives
      everyone's probability. With PLANNED-only demand, a direct 選課 does
      not change the probability shown for that course. The same row is
      therefore never both 已選上 and part of the 抽籤分母.
    - ``exclude_student`` drops that student's own PLANNED rows from the
      count, so the estimate reflects the OTHER competitors rather than the
      viewer's own picks; a student's own planning never changes the odds
      they see.

    Args:
        course_codes: Optional whitelist. When supplied the simulator is
            seeded only with rows for those codes — useful for UC-14
            which simulates a tight set of courses rather than the full
            13K-row catalog. Pre-fix the page took ~22 s because it counted
            applicants per course in a Python loop (1 query per
            CourseRecord, ~13K queries).
        exclude_student: When given, that student's own PLANNED rows are
            excluded from the applicant count (self-feedback removal).

    Performance: the per-course applicant count is annotated in a single
    aggregate query via ``Count(..., filter=...)``. Combined with the
    optional whitelist the page responds in well under 5 s.
    """
    from django.db.models import Count, Q

    from apps.core import semester as current_semester

    # Only the current term's lottery pool competes for this term's seats;
    # a stale PLANNED row from a past semester must not inflate the demand.
    applicant_filter = Q(
        enrollments__status=StudentCourseEnrollmentRecord.Status.PLANNED,
        enrollments__semester=current_semester.CODE,
    )
    if exclude_student is not None and exclude_student.pk:
        applicant_filter &= ~Q(enrollments__student=exclude_student)

    qs = CourseRecord.objects.all()
    if course_codes is not None:
        qs = qs.filter(code__in=course_codes)
    qs = qs.annotate(
        applicants=Count("enrollments", filter=applicant_filter),
    ).values("code", "capacity", "applicants")

    historical: dict[str, dict[str, int]] = {}
    for row in qs:
        applicants = row["applicants"] or 0
        if applicants == 0:
            continue
        capacity = row["capacity"] or 0
        historical[row["code"]] = {
            "total_applicants": applicants,
            "got_in_count": min(applicants, capacity) if capacity else applicants,
        }
    return EnrollmentSimulator(historical_data=historical)


# ---------------------------------------------------------------------------
# Persisted TimetableVersion <-> domain bridge
# ---------------------------------------------------------------------------


def _record_to_domain_version(record: TimetableVersionRecord) -> TimetableVersion:
    return TimetableVersion(
        version_id=record.version_id,
        course_codes=tuple(record.course_codes),
    )


def load_planner_versions(student_record: StudentRecord) -> list[TimetableVersion]:
    """Return all saved versions for the student, newest-first (by updated_at).

    Pure read: does NOT mutate the planner / DB. Use this when seeding a
    UI list (UC-4 compare picker, UC-16 calendar sync source list).
    """
    return [
        _record_to_domain_version(record)
        for record in TimetableVersionRecord.objects.filter(student=student_record)
    ]


def load_active_planner_version(
    student_record: StudentRecord,
) -> TimetableVersion | None:
    """Return the version currently flagged ``is_active`` for this student."""
    record = (
        TimetableVersionRecord.objects
        .filter(student=student_record, is_active=True)
        .first()
    )
    return _record_to_domain_version(record) if record is not None else None


@transaction.atomic
def save_planner_versions(
    student_record: StudentRecord,
    planner: TimetablePlanner,
    *,
    semester: str = "",
) -> None:
    """Mirror ``planner._versions`` into TimetableVersionRecord rows.

    Idempotent: every (student, version_id) is upserted via
    ``update_or_create``. Versions present in the DB but absent from the
    planner are pruned so the persistence layer reflects the planner's
    current state exactly. ``planner._active_version_id`` drives the
    ``is_active`` flag.
    """
    active_id = planner._active_version_id
    kept_ids: list[str] = []
    for version in planner._versions:
        TimetableVersionRecord.objects.update_or_create(
            student=student_record,
            version_id=version.version_id,
            defaults={
                "course_codes": list(version.course_codes),
                "semester": semester,
                "is_active": version.version_id == active_id,
            },
        )
        kept_ids.append(version.version_id)

    # Drop stale rows the in-memory planner has discarded.
    TimetableVersionRecord.objects.filter(student=student_record).exclude(
        version_id__in=kept_ids,
    ).delete()
