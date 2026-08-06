"""Where a course's meeting times come from, for one academic term.

The catalog row (``CourseRecord.timeslots`` / ``CourseRecord.classroom``)
used to be the only answer, and every scheduling reader in the project
took it: the timetable grid, conflict detection, the UC-1 time filters
and the UC-16 ICS export. That is wrong for the same reason
``import_term_offerings`` is careful never to update an existing
``CourseRecord``: a meeting time belongs to a TERM's offering, while the
catalog row belongs to the course and carries whatever a teacher edited
through the portal. Keeping the two glued together forces a choice
between reverting teacher edits at every import and showing last year's
timetable after every rollover. On the 115-1 payload that second cost is
1295 of 2160 known course codes meeting at a different time than the
catalog says, and 1863 in a different room.

Resolution order for one (course, term), implemented once here and used
by every reader:

1. ``CourseTermScheduleOverride`` — a teacher's edit for THAT term. It
   wins over the imported data and neither importer can touch it.
2. The term's ``CourseOffering``, when it carries ``CourseOfferingTimeSlot``
   rows. Classroom comes from the same offering, so a course can never
   show this term's time next to last term's room.
3. The ``CourseRecord`` catalog row.

An offering with NO timeslot rows falls through to the catalog rather
than blanking the timetable. That shape is common and does not mean "the
course never meets": ``seed_data`` writes offerings with no slots at all,
and ``import_term_offerings`` drops slots whose period code it cannot
resolve (NTNU's "0" early-bird hour) while still writing the offering.

A blank ``classroom`` on an offering that DOES carry timeslot rows is
deliberately not treated the same way: the answer stays empty rather
than borrowing the catalog's room. The fallthrough above is a decision
about the whole schedule (this term said nothing at all), while a room
alone cannot fall back without producing precisely the mix this module
forbids — this term's hour printed next to a room the course sat in some
other term. Every reader renders 「教室未定」 for an empty room, which is
honest; sending a student to last term's room is not. Same rule as
``_load_slots`` refusing to invent a period integer.

Everything is resolved through a ``TermScheduleIndex`` so a catalog-wide
reader pays a fixed handful of queries instead of one per course. Call
``current_term_index(records)`` once per view and pass it down; the
single-record helpers below build a one-row index for call sites where
that is not worth the plumbing.
"""
from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import time

from apps.core import semester as current_semester
from apps.core.models import (
    CourseOffering,
    CourseOfferingTimeSlot,
    CourseRecord,
    CourseTermScheduleOverride,
    SchoolPeriodSchedule,
)

logger = logging.getLogger(__name__)

DEFAULT_SCHOOL = "ntnu"

SOURCE_OVERRIDE = "override"
SOURCE_OFFERING = "offering"
SOURCE_CATALOG = "catalog"

# Canonical NTNU period codes in chronological order; index + 1 is the
# 1..15 integer stored in ``CourseRecord.timeslots`` and expected by
# ``domain.core.timeslot.TimeSlot``. Same list as
# ``apps.courses.views.NTNU_DEFAULT_PERIODS`` and
# ``apps.teacher.forms._PERIOD_CODES``; used only when a school has no
# ``SchoolPeriodSchedule`` rows to derive the order from.
_FALLBACK_PERIOD_CODES: tuple[str, ...] = (
    "1", "2", "3", "4", "5", "6", "7", "8", "9", "10",
    "A", "B", "C", "D", "E",
)

# Above this many distinct codes an ``IN`` list costs more than reading
# the term outright, so the index stops narrowing and fetches the whole
# term (115-1 is 3243 offerings over 2372 codes).
_CODE_FILTER_LIMIT = 500


def slot_keys(timeslots: Iterable[dict]) -> tuple[tuple[int, int], ...]:
    """Sorted ``(day, period)`` pairs — the identity of a meeting list.

    Comparing raw dicts would call two identical schedules different
    because one carries wall-clock metadata and the other does not. Every
    "did this schedule actually change?" test in the project goes through
    here so they all answer the same way: ``sync_teacher_override``
    deciding whether a teacher still agrees with the term's data, and
    ``EditCourseView`` deciding whether a submitted form differs from the
    one it rendered.
    """
    return tuple(sorted(
        (slot.get("day"), slot.get("period"))
        for slot in timeslots
        if isinstance(slot, dict)
    ))


@dataclass(frozen=True)
class CourseSchedule:
    """The meeting times and room one course has in one term.

    ``source`` names which of the three layers answered; readers ignore
    it but it makes a wrong timetable diagnosable from a log line.
    """

    timeslots: tuple[dict, ...]
    classroom: str
    source: str

    def slot_keys(self) -> tuple[tuple[int, int], ...]:
        """Sorted ``(day, period)`` pairs — the identity of a schedule."""
        return slot_keys(self.timeslots)


@dataclass(frozen=True)
class _Offering:
    """One section of a course in the indexed term."""

    serial_number: str
    teacher_name: str
    classroom: str
    timeslots: tuple[dict, ...]


def _catalog_schedule(record: CourseRecord) -> CourseSchedule:
    slots = record.timeslots if isinstance(record.timeslots, list) else []
    return CourseSchedule(
        timeslots=tuple(s for s in slots if isinstance(s, dict)),
        classroom=record.classroom or "",
        source=SOURCE_CATALOG,
    )


def _record_school(record: CourseRecord) -> str:
    return getattr(record, "school", "") or DEFAULT_SCHOOL


def _clock(value: time | None) -> str:
    return value.strftime("%H:%M") if value is not None else ""


class TermScheduleIndex:
    """Resolved scheduling data for one term, for a set of courses.

    Built with at most four queries regardless of how many courses it
    covers. Snapshot semantics: it is read-only and safe to pass around
    a request, but it will not see a write made after ``build``.
    """

    def __init__(
        self,
        *,
        year: int,
        term: int,
        offerings: dict[tuple[str, str], list[_Offering]] | None = None,
        overrides: dict[int, CourseSchedule] | None = None,
    ) -> None:
        self.year = year
        self.term = term
        self._offerings = offerings or {}
        self._overrides = overrides or {}

    # -- construction ---------------------------------------------------

    @classmethod
    def build(
        cls,
        records: Iterable[CourseRecord] | None = None,
        *,
        year: int | None = None,
        term: int | None = None,
    ) -> TermScheduleIndex:
        """Index ``records`` (or the whole catalog when ``None``).

        Passing the records lets the index narrow its queries; passing
        ``None`` indexes every offering in the term, which is what a
        catalog-wide reader needs anyway.
        """
        year = current_semester.YEAR if year is None else year
        term = current_semester.TERM if term is None else term

        codes: set[str] | None = None
        schools: set[str] = set()
        course_ids: list[int] = []
        if records is not None:
            codes = set()
            for record in records:
                codes.add(record.code)
                schools.add(_record_school(record))
                if record.pk:
                    course_ids.append(record.pk)
            if not codes:
                return cls(year=year, term=term)

        narrow = codes is not None and len(codes) <= _CODE_FILTER_LIMIT
        offering_rows = CourseOffering.objects.filter(year=year, term=term)
        if narrow:
            offering_rows = offering_rows.filter(
                course_code__in=codes, school__in=schools,
            )
        rows = list(offering_rows.values(
            "id", "school", "course_code", "serial_number",
            "teacher_name", "classroom",
        ))

        slots_by_offering = cls._load_slots(rows, year=year, term=term, narrow=narrow)
        offerings: dict[tuple[str, str], list[_Offering]] = {}
        for row in rows:
            slots = slots_by_offering.get(row["id"], ())
            if not slots:
                # No usable meeting rows — this section says nothing
                # about the schedule, so it must not shadow the catalog.
                continue
            key = (row["school"] or DEFAULT_SCHOOL, row["course_code"])
            offerings.setdefault(key, []).append(_Offering(
                serial_number=row["serial_number"] or "",
                teacher_name=row["teacher_name"] or "",
                classroom=row["classroom"] or "",
                timeslots=slots,
            ))

        return cls(
            year=year,
            term=term,
            offerings=offerings,
            overrides=cls._load_overrides(
                year=year,
                term=term,
                course_ids=course_ids if records is not None else None,
            ),
        )

    @classmethod
    def _load_slots(
        cls,
        rows: Sequence[dict],
        *,
        year: int,
        term: int,
        narrow: bool,
    ) -> dict[int, tuple[dict, ...]]:
        if not rows:
            return {}
        slot_rows = CourseOfferingTimeSlot.objects.filter(
            offering__year=year, offering__term=term,
        )
        if narrow:
            slot_rows = slot_rows.filter(
                offering_id__in=[row["id"] for row in rows],
            )
        slot_values = list(slot_rows.values(
            "offering_id", "day", "period_code", "start_time", "end_time",
        ))
        if not slot_values:
            return {}

        school_by_offering = {
            row["id"]: (row["school"] or DEFAULT_SCHOOL) for row in rows
        }
        period_maps: dict[str, dict[str, int]] = {}
        by_offering: dict[int, list[dict]] = {}
        for value in slot_values:
            school = school_by_offering.get(value["offering_id"])
            if school is None:
                # Slot for an offering outside this index's scope.
                continue
            if school not in period_maps:
                period_maps[school] = _period_code_to_int(school)
            period = period_maps[school].get(value["period_code"])
            if period is None:
                # Never fabricate a period integer: TimeSlot requires
                # 1..15 and every reader keys cells on it.
                logger.warning(
                    "Term %s-%s offering %s has unmappable period code %r "
                    "for school %s; slot dropped from the effective schedule",
                    year, term, value["offering_id"], value["period_code"],
                    school,
                )
                continue
            by_offering.setdefault(value["offering_id"], []).append({
                "day": value["day"],
                "period": period,
                "period_code": value["period_code"],
                "school": school,
                "start_time": _clock(value["start_time"]),
                "end_time": _clock(value["end_time"]),
            })
        return {
            offering_id: tuple(sorted(
                slots, key=lambda s: (s["day"], s["period"]),
            ))
            for offering_id, slots in by_offering.items()
        }

    @classmethod
    def _load_overrides(
        cls, *, year: int, term: int, course_ids: list[int] | None,
    ) -> dict[int, CourseSchedule]:
        if course_ids is not None and not course_ids:
            return {}
        rows = CourseTermScheduleOverride.objects.filter(year=year, term=term)
        if course_ids is not None:
            rows = rows.filter(course_id__in=course_ids)
        return {
            row["course_id"]: CourseSchedule(
                timeslots=tuple(
                    s for s in (row["timeslots"] or []) if isinstance(s, dict)
                ),
                classroom=row["classroom"] or "",
                source=SOURCE_OVERRIDE,
            )
            for row in rows.values("course_id", "timeslots", "classroom")
        }

    # -- reading --------------------------------------------------------

    def schedule_for(
        self, record: CourseRecord, *, use_override: bool = True,
    ) -> CourseSchedule:
        """The schedule ``record`` has in this index's term."""
        if use_override and record.pk:
            override = self._overrides.get(record.pk)
            if override is not None:
                return override
        section = self._pick_section(record)
        if section is not None:
            return CourseSchedule(
                timeslots=section.timeslots,
                classroom=section.classroom,
                source=SOURCE_OFFERING,
            )
        return _catalog_schedule(record)

    def timeslots_for(self, record: CourseRecord) -> list[dict]:
        return [dict(slot) for slot in self.schedule_for(record).timeslots]

    def classroom_for(self, record: CourseRecord) -> str:
        return self.schedule_for(record).classroom

    def _pick_section(self, record: CourseRecord) -> _Offering | None:
        """Choose which section of a multi-section course speaks for it.

        Enrolment, the catalog and the portal are all keyed on the course
        code, so the system cannot tell which 開課序號 a student is in
        (115-1 lists 3243 sections over 2372 codes). Prefer the section
        taught by the catalog row's instructor, then the lowest serial
        number, so the answer is deterministic and matches the section
        the importer created the catalog row from as often as it can.
        """
        sections = self._offerings.get((_record_school(record), record.code))
        if not sections:
            return None
        teacher = getattr(record, "teacher", None)
        teacher_name = teacher.name if teacher is not None else ""
        return min(
            sections,
            key=lambda s: (
                0 if teacher_name and s.teacher_name == teacher_name else 1,
                s.serial_number,
            ),
        )


def _period_code_to_int(school: str) -> dict[str, int]:
    """``{period_code: 1-based int}`` for ``school``'s default campus.

    Derived from ``SchoolPeriodSchedule`` exactly the way
    ``import_data.TimeConverter`` derives it — chronological order with
    the auxiliary "0" period excluded — so the integers this module
    produces are the same ones already stored in ``CourseRecord.timeslots``.
    Falls back to the NTNU layout when the school has no rows, which is
    also what ``apps.courses.views._period_to_int_for`` does for the grid.
    """
    rows = list(
        SchoolPeriodSchedule.objects
        .filter(school=school, campus="")
        .values_list("period_code", "start_time")
    )
    if not rows:
        rows = list(
            SchoolPeriodSchedule.objects
            .filter(school=school)
            .values_list("period_code", "start_time")
        )
    rows = [row for row in rows if row[0] != "0"]
    if not rows:
        return {code: i + 1 for i, code in enumerate(_FALLBACK_PERIOD_CODES)}
    rows.sort(key=lambda row: row[1])
    return {code: i + 1 for i, (code, _start) in enumerate(rows)}


# ---------------------------------------------------------------------------
# Call-site helpers
# ---------------------------------------------------------------------------


def current_term_index(
    records: Iterable[CourseRecord] | None = None,
) -> TermScheduleIndex:
    """Index the CURRENT term. Build one per view and pass it down."""
    return TermScheduleIndex.build(records)


def effective_schedule(
    record: CourseRecord,
    *,
    index: TermScheduleIndex | None = None,
    year: int | None = None,
    term: int | None = None,
) -> CourseSchedule:
    """One course's schedule for the current term (or the given one).

    Builds a one-row index when none is supplied, which costs a couple
    of queries — fine for a detail page, wrong inside a loop. Loops
    should build one index with ``current_term_index`` instead.
    """
    if index is None:
        index = TermScheduleIndex.build([record], year=year, term=term)
    return index.schedule_for(record)


def effective_timeslots(
    record: CourseRecord, *, index: TermScheduleIndex | None = None,
) -> list[dict]:
    """Meeting times to show for ``record`` this term."""
    return [dict(slot) for slot in effective_schedule(record, index=index).timeslots]


def effective_classroom(
    record: CourseRecord, *, index: TermScheduleIndex | None = None,
) -> str:
    """Room to show for ``record`` this term."""
    return effective_schedule(record, index=index).classroom


# ---------------------------------------------------------------------------
# The teacher portal's write path
# ---------------------------------------------------------------------------


def sync_teacher_override(
    record: CourseRecord,
    *,
    timeslots: list[dict],
    classroom: str,
    year: int | None = None,
    term: int | None = None,
) -> str:
    """Record (or retire) a teacher's per-term schedule override.

    ``timeslots`` / ``classroom`` are what the teacher just submitted.
    The row exists only while that disagrees with what the term's own
    data says, so:

    - it is written when the teacher moves a class away from the
      imported time, which is the case the offering layer would
      otherwise overrule;
    - it is deleted when the teacher's schedule matches the imported one
      again, handing authority back to the term's data (and to the next
      import) instead of freezing a stale copy;
    - it is never written for a course whose term has no offering,
      because there the catalog row the caller just saved is already the
      effective schedule.

    Returns ``"created"`` / ``"updated"`` / ``"cleared"`` / ``"unchanged"``
    for the caller's log line.
    """
    year = current_semester.YEAR if year is None else year
    term = current_semester.TERM if term is None else term
    submitted = CourseSchedule(
        timeslots=tuple(s for s in (timeslots or []) if isinstance(s, dict)),
        classroom=classroom or "",
        source=SOURCE_OVERRIDE,
    )
    index = TermScheduleIndex.build([record], year=year, term=term)
    term_schedule = index.schedule_for(record, use_override=False)

    agrees = (
        submitted.slot_keys() == term_schedule.slot_keys()
        and submitted.classroom == term_schedule.classroom
    )
    if agrees:
        deleted, _ = CourseTermScheduleOverride.objects.filter(
            course=record, year=year, term=term,
        ).delete()
        return "cleared" if deleted else "unchanged"

    _row, created = CourseTermScheduleOverride.objects.update_or_create(
        course=record,
        year=year,
        term=term,
        defaults={
            "timeslots": [dict(slot) for slot in submitted.timeslots],
            "classroom": submitted.classroom,
        },
    )
    return "created" if created else "updated"
