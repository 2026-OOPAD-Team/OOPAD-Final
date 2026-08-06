"""Settle one finished term's enrollment rows (學期結算).

``StudentCourseEnrollmentRecord``'s docstring has promised
``enrolled --(finish term)--> completed`` since the model was written,
and nothing implemented it: a grep over every management command finds
only ``seed_data`` and ``resync_credit_buckets`` touching COMPLETED. So a
term that ended left its rows ENROLLED forever, and two things broke at
the 115-1 rollover rehearsal:

1. The active-schedule queries are current-term scoped (P18), so a 114-2
   row correctly drops off 當前課表 — but nothing puts it anywhere else.
   The 歷年學期 panel now reads past-term rows whatever their status
   (``apps/planner/views.py``), so the page is honest before this command
   runs; running it is what turns 尚未結算 into a real completion.
2. Graduation credit accrual counts COMPLETED rows only
   (``apps/graduation/services.py``), so nobody's 114-2 courses had ever
   counted toward their degree. Closing the term is what starts them
   counting — expect every affected student's 完成度 to jump. That is the
   correct outcome, not a bug; see the runbook in ``docs/deployment.md``.

Settlement rules, one per starting status:

``enrolled -> completed``
    The student was enrolled through the end of a term that is now over,
    which is what "took the course" means. ``grade`` and
    ``credits_earned`` are deliberately left untouched: this app has no
    grade feed, and inventing one would be fabricating a transcript.
    ``credits_earned = None`` already means "use the catalog credits" to
    every reader (``load_student_total_completed_credits``,
    ``sync_credit_buckets_from_completions``).

``planned -> dropped``
    A plan for a term that has ended can never be acted on. It must NOT
    become COMPLETED — the student never enrolled, so awarding those
    credits would invent courses they never sat. DROPPED is the existing
    terminal "not taken, earns nothing" state, and moving there is also
    what takes the row out of ``build_graduation_plan``'s
    ``planned_course_semesters`` map, which otherwise keeps reporting the
    course as scheduled in a term that is over.

``dropped -> dropped``, ``completed -> completed``
    Already settled. Never rewritten, which is what makes a second run a
    no-op.

Refusals. The term to close must be strictly BEFORE the configured
current term (``apps.core.semester``), never the configured term itself
and never a future one. The authority is the configured term, not
today's date, for the same reason the term itself is not derived from
the calendar: offerings are imported one term at a time, and the
configured value is the operator's explicit statement of which term the
site is serving. Roll the term first (steps 1-4 of the runbook), then
close the one behind it.

Because this rewrites real student history it is reversible in principle,
but only if the operator takes the status snapshot the command prints
before it writes. ``--resync-only`` recomputes the derived 學分桶 rows
without touching a single status, which is the second half of the undo.

Usage::

    uv run python manage.py close_term --term 114-2 --dry-run
    uv run python manage.py close_term --term 114-2
    uv run python manage.py close_term --term 114-2 --resync-only
"""
from __future__ import annotations

import logging

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction

from apps.core import semester as current_semester
from apps.core.models import StudentCourseEnrollmentRecord, StudentRecord

logger = logging.getLogger(__name__)

Status = StudentCourseEnrollmentRecord.Status

# (from, to) settlement pairs, applied in this order. See the module
# docstring for why each one is what it is.
TRANSITIONS: tuple[tuple[str, str], ...] = (
    (Status.ENROLLED, Status.COMPLETED),
    (Status.PLANNED, Status.DROPPED),
)

# Statuses that are already settled and are never rewritten.
SETTLED: tuple[str, ...] = (Status.COMPLETED, Status.DROPPED)

# Per-student failure lines are capped so a full production run stays
# readable in the deploy log; the totals above them are always exact.
_MAX_DETAIL_LINES = 20

_LABEL_WIDTH = 26


class _DryRunRollbackError(Exception):
    """Internal signal that unwinds the transaction after a dry run."""

    def __init__(self, stats: dict) -> None:
        super().__init__("dry run")
        self.stats = stats


def backup_table_name(term: str) -> str:
    """Name of the status snapshot table the undo procedure reads."""
    return f"close_term_backup_{term.replace('-', '_')}"


class Command(BaseCommand):
    help = (
        "Close a finished term: enrolled rows become completed, planned rows "
        "become dropped. Refuses the current term and any future one."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--term",
            required=True,
            help="Term to close, e.g. 114-2. Must be before the current term.",
        )
        parser.add_argument(
            "--dry-run",
            dest="dry_run",
            action="store_true",
            help=(
                "Report what would change and write nothing. Runs the real "
                "settlement inside a transaction that is rolled back, so the "
                "numbers are the ones the real run produces."
            ),
        )
        parser.add_argument(
            "--resync-only",
            dest="resync_only",
            action="store_true",
            help=(
                "Recompute the derived 學分桶 snapshot for the term's students "
                "and change no status at all. This is the second half of the "
                "undo procedure, and the way to retry a failed re-sync."
            ),
        )

    def handle(self, *args: object, **options: object) -> None:
        term: str = str(options["term"]).strip()
        dry_run = bool(options["dry_run"])
        resync_only = bool(options["resync_only"])

        self._validate(term)

        total = StudentCourseEnrollmentRecord.objects.filter(semester=term).count()
        self.stdout.write(f"close_term {term}: {total} enrollment rows in this term")
        if not resync_only:
            self._print_backup_hint(term)

        if dry_run:
            try:
                with transaction.atomic():
                    stats = self._close(term, resync_only=resync_only)
                    raise _DryRunRollbackError(stats)
            except _DryRunRollbackError as signal:
                stats = signal.stats
        else:
            stats = self._close(term, resync_only=resync_only)

        self._report(stats, term=term, dry_run=dry_run, resync_only=resync_only)

    # ------------------------------------------------------------------

    def _validate(self, term: str) -> None:
        """Refuse anything that is not a term already behind the current one."""
        try:
            target = current_semester.parse_code(term)
        except ValueError as exc:
            logger.error("close_term refused a malformed term %r: %s", term, exc)
            raise CommandError(
                f"學期代碼格式錯誤: {term!r}（應為 114-2 這種形式）。"
            ) from exc

        if target == current_semester.TUPLE:
            logger.error(
                "close_term refused to close the configured current term %s",
                term,
            )
            raise CommandError(
                f"拒絕結算 {term}：這就是目前設定的學期"
                f"（{current_semester.CODE}）。結算會把本學期每一筆修課紀錄"
                f"改成已完成或已退選。請先依 docs/deployment.md 的"
                f" Term rollover runbook 把學期推進到下一期，再結算這一期。"
            )
        if target > current_semester.TUPLE:
            logger.error(
                "close_term refused to close the future term %s (current is %s)",
                term, current_semester.CODE,
            )
            raise CommandError(
                f"拒絕結算 {term}：這個學期還沒到"
                f"（目前設定的學期是 {current_semester.CODE}）。"
            )

    def _print_backup_hint(self, term: str) -> None:
        table = backup_table_name(term)
        self.stdout.write(
            "This rewrites student history. Take the status snapshot FIRST "
            "so the run can be undone:"
        )
        self.stdout.write(
            f"  CREATE TABLE {table} AS SELECT id, status "
            f"FROM core_studentcourseenrollmentrecord WHERE semester = '{term}';"
        )

    def _close(self, term: str, *, resync_only: bool) -> dict:
        rows = StudentCourseEnrollmentRecord.objects.filter(semester=term)
        stats: dict = {
            "transitions": {},
            "settled": {},
            "unrecognised": 0,
            "resynced": 0,
            "failed": [],
        }
        for source, _target in TRANSITIONS:
            stats["transitions"][source] = rows.filter(status=source).count()
        for status in SETTLED:
            stats["settled"][status] = rows.filter(status=status).count()
        known = {source for source, _ in TRANSITIONS} | set(SETTLED)
        stats["unrecognised"] = rows.exclude(status__in=known).count()

        # Students whose COMPLETED set is about to change (or, under
        # --resync-only, every student who has a row in the term at all —
        # the undo restores statuses first, so the caller cannot know
        # which of them moved).
        resync_filter = rows if resync_only else rows.filter(status=Status.ENROLLED)
        student_ids = sorted(
            set(resync_filter.values_list("student_id", flat=True))
        )

        if not resync_only:
            # Two bulk UPDATEs in one transaction: either the whole term
            # settles or none of it does. The counters above were read
            # before the writes, so they describe the starting state.
            with transaction.atomic():
                for source, target in TRANSITIONS:
                    if stats["transitions"][source]:
                        rows.filter(status=source).update(status=target)

        # The 學分桶 table is a derived snapshot, recomputed per student.
        # It is deliberately NOT inside the transaction above: on a real
        # production term that loop is thousands of students long, and
        # holding write locks on every bucket row for its duration would
        # stall the site. A student whose re-sync fails keeps their old
        # buckets and is reported; re-run with --resync-only to retry.
        for student in StudentRecord.objects.filter(id__in=student_ids).order_by("id"):
            try:
                self._resync(student)
            except Exception as exc:
                logger.exception(
                    "close_term could not re-sync 學分桶 for student %s",
                    student.student_id,
                )
                stats["failed"].append((student.student_id, str(exc)))
                continue
            stats["resynced"] += 1
        return stats

    @staticmethod
    def _resync(student: StudentRecord) -> None:
        from apps.graduation.services import sync_credit_buckets_from_completions

        with transaction.atomic():
            sync_credit_buckets_from_completions(student)

    # ------------------------------------------------------------------

    def _report(
        self, stats: dict, *, term: str, dry_run: bool, resync_only: bool,
    ) -> None:
        if resync_only:
            header = (
                f"{term} 學分桶 dry run (nothing written):"
                if dry_run
                else f"{term} 學分桶 re-synced (no status changed):"
            )
        else:
            header = (
                f"{term} dry run (nothing written):"
                if dry_run
                else f"{term} closed:"
            )
        self.stdout.write(header)

        for source, target in TRANSITIONS:
            count = 0 if resync_only else stats["transitions"][source]
            self.stdout.write(self._line(f"{source} -> {target}", count))
        for status in SETTLED:
            self.stdout.write(
                self._line(f"{status} (unchanged)", stats["settled"][status])
            )
        self.stdout.write(self._line("students resynced", stats["resynced"]))

        if stats["unrecognised"]:
            # Never silently ignored: a status outside the four choices is
            # data this command has no settlement rule for, so it is left
            # alone and named.
            self.stdout.write(self.style.WARNING(
                self._line("unrecognised status", stats["unrecognised"])
                + "  (left untouched)"
            ))

        failed = stats["failed"]
        if failed:
            self.stdout.write(self.style.ERROR(
                f"  {len(failed)} students' 學分桶 could not be re-synced "
                f"(statuses are settled, their buckets are stale; re-run "
                f"with --resync-only):"
            ))
            for student_id, reason in failed[:_MAX_DETAIL_LINES]:
                self.stdout.write(f"    {student_id}: {reason}")
            if len(failed) > _MAX_DETAIL_LINES:
                self.stdout.write(
                    f"    ... and {len(failed) - _MAX_DETAIL_LINES} more"
                )

        if dry_run:
            self.stdout.write(
                "Nothing was written. Re-run without --dry-run to apply."
            )
        elif resync_only:
            self.stdout.write(self.style.SUCCESS(
                "No enrollment status was changed."
            ))
        else:
            table = backup_table_name(term)
            if any(stats["transitions"].values()):
                self.stdout.write(self.style.SUCCESS(
                    "Graduation totals for these students now include this "
                    "term's credits; completion percentages will jump."
                ))
            else:
                # A re-run on an already-closed term. Saying the numbers
                # jumped would be a lie the operator has no way to check.
                self.stdout.write(self.style.SUCCESS(
                    "Nothing left to settle; this term was already closed."
                ))
            self.stdout.write("To undo, from the snapshot taken before the run:")
            self.stdout.write(
                f"  UPDATE core_studentcourseenrollmentrecord AS r "
                f"SET status = b.status FROM {table} AS b "
                f"WHERE r.id = b.id AND r.status <> b.status;"
            )
            self.stdout.write(
                f"  uv run python manage.py close_term --term {term} --resync-only"
            )

    @staticmethod
    def _line(label: str, count: int) -> str:
        return f"  {label.ljust(_LABEL_WIDTH)}{count}"
