"""Repair 學分桶 rows stranded by a rule ``code_prefix`` re-key (P5).

``0006_isolate_program_bucket_keys`` re-keyed every 學程 (PROGRAM) rule's
``code_prefix`` to ``prefix#program_code`` but only widened the bucket
column — no data step re-keyed the ``StudentCreditBucketRecord`` rows that
were already written under the bare prefix. Every read path looks credits
up by exact key (``load_student_taken_credits`` feeding
``CreditRule.evaluate`` and the UC-6 dashboard), so a student who synced
before that deploy reads 0 earned on the 學程 ring with a full deficit,
which also flows into the UC-7 feasibility verdict as a bogus shortfall.
Nothing heals it on its own: the sync runs only on program join, identity
join / leave and a 修課紀錄 POST, and ``seed_data`` skips a populated DB.

The migration is not the only source of that shape. ``import_course_
structure`` runs on every deploy and ``update_or_create``s each rule's
``code_prefix`` keyed on (requirement, name), including the synthetic
``prefix#E`` key it picks when every 系選修 course shares the 系必修
prefix. A structure re-import that moves a MAJOR / 雙主修 / 輔系 rule from
``EDU`` to ``EDU#E`` strands that student's buckets exactly the same way,
so detection here is based on the stored bucket KEYS versus the keys the
student's current rules ask for, never on the identity type.

Renaming the stored keys is NOT a valid repair — the bare "CSC" key is
legitimately shared with the 系選修 rule, so a blind rename corrupts that
rule's bucket. This command instead re-runs the existing
``sync_credit_buckets_from_completions``, which deletes and recomputes
every bucket row of one student from their COMPLETED enrollments.

Usage::

    python manage.py resync_credit_buckets --dry-run   # report only
    python manage.py resync_credit_buckets

Safe to re-run against a populated production database: only students who
actually hold bucket rows are scanned, a student whose stored keys already
match their rules is never even opened in a transaction, each repair is
written in its own short transaction, a student whose recomputed buckets
turn out identical is rolled back untouched, and a student whose recompute
would leave nothing behind (no COMPLETED enrollment rows, or none matching
a current rule) is skipped so directly-seeded fixture / legacy buckets are
never wiped.
"""
from __future__ import annotations

import logging

from django.core.management.base import BaseCommand, CommandParser
from django.db import transaction
from django.db.models import QuerySet

from apps.core.models import StudentCourseEnrollmentRecord, StudentRecord
from apps.graduation.models import StudentCreditBucketRecord
from apps.graduation.services import (
    load_student_bucket_overrides,
    load_student_identities,
    sync_credit_buckets_from_completions,
)
from domain.graduation.tracker import _find_bucket_prefix, _gather_rule_prefixes

logger = logging.getLogger(__name__)

# Per-student detail lines are capped so a full production run stays
# readable in the deploy log; the totals above them are always exact.
_MAX_DETAIL_LINES = 20


class Command(BaseCommand):
    help = (
        "Re-sync 學分桶 for students whose stored bucket keys no longer "
        "match the keys their current 畢業條件 rules ask for."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--dry-run",
            dest="dry_run",
            action="store_true",
            help=(
                "Report how many students would be re-synced and leave the "
                "database untouched."
            ),
        )

    def handle(self, *args: object, **options: object) -> None:
        dry_run = bool(options["dry_run"])

        scanned = 0
        skipped = 0
        skipped_unmatched = 0
        repaired: list[tuple[str, str]] = []
        failed: list[tuple[str, str]] = []

        for student in self._candidates():
            scanned += 1
            expected = self._expected_bucket_keys(student)
            if set(self._snapshot(student)) == expected:
                # Stored keys are exactly the ones the current rules ask
                # for, so nothing was stranded by a re-key. Leave the rows
                # alone without even opening a transaction.
                continue
            # A student with no COMPLETED rows has nothing to recompute from;
            # syncing them would delete their directly-seeded buckets and
            # write nothing back (the same data the total-credit fallback in
            # ``load_student_total_completed_credits`` relies on).
            if not self._has_completed_enrollments(student):
                skipped += 1
                continue
            if not expected:
                # Completed rows exist but none of them resolve to a bucket
                # under the current rules, so the recompute would delete
                # every row and write nothing back. A re-key strand always
                # leaves at least one reachable key, so this is legacy data
                # the command has no repair for — report it, do not wipe it.
                skipped_unmatched += 1
                continue
            try:
                change = self._resync(student, dry_run=dry_run)
            except Exception as exc:
                # One unrepairable student must not abort a production run:
                # its transaction already rolled back, so report it and move on.
                logger.exception(
                    "resync_credit_buckets failed for student %s",
                    student.student_id,
                )
                failed.append((student.student_id, str(exc)))
                continue
            if change is not None:
                repaired.append((student.student_id, change))

        self._report(
            scanned=scanned, skipped=skipped,
            skipped_unmatched=skipped_unmatched, repaired=repaired,
            failed=failed, dry_run=dry_run,
        )

    # ------------------------------------------------------------------

    def _candidates(self) -> QuerySet[StudentRecord]:
        """Every student who actually holds bucket rows.

        Deliberately NOT filtered on identity type: a rule's
        ``code_prefix`` can move under any identity (migration 0006 for
        學程, an ``import_course_structure`` re-import for MAJOR / 雙主修 /
        輔系), and it is the stored keys that say whether that happened.
        A student with no bucket rows has nothing stranded, which keeps
        the scan bounded to rows this command could actually repair.
        """
        return (
            StudentRecord.objects
            .filter(graduation_credit_buckets__isnull=False)
            .distinct()
            .order_by("id")
        )

    def _expected_bucket_keys(self, student: StudentRecord) -> set[str]:
        """Bucket keys the student's CURRENT rules ask for.

        Mirrors the bucket resolution of
        ``sync_credit_buckets_from_completions`` (same override table, same
        longest-prefix fallback) but collects only the KEYS and writes
        nothing, so a healthy student is never pushed through a
        delete / insert cycle merely to discover that nothing changed.
        Keep this in step with that function if its bucket resolution
        changes; the resulting set is compared against the stored keys and
        a mismatch is what marks a student stranded.
        """
        prefixes: set[str] = set()
        for identity in load_student_identities(student):
            prefixes |= _gather_rule_prefixes(identity.get_rules())
        overrides = load_student_bucket_overrides(student)

        keys: set[str] = set()
        completed_codes = (
            StudentCourseEnrollmentRecord.objects
            .filter(
                student=student,
                status=StudentCourseEnrollmentRecord.Status.COMPLETED,
            )
            .values_list("course__code", flat=True)
        )
        for code in completed_codes:
            buckets = overrides.get(code)
            if not buckets:
                fallback = _find_bucket_prefix(code, prefixes)
                buckets = (fallback,) if fallback is not None else ()
            keys.update(buckets)
        return keys

    def _has_completed_enrollments(self, student: StudentRecord) -> bool:
        return (
            StudentCourseEnrollmentRecord.objects
            .filter(
                student=student,
                status=StudentCourseEnrollmentRecord.Status.COMPLETED,
            )
            .exists()
        )

    def _resync(self, student: StudentRecord, *, dry_run: bool) -> str | None:
        """Re-sync one student. Returns a change description, or None.

        Running the sync is the only way to learn the recomputed state, so
        it always runs inside a per-student transaction that is rolled back
        when the result turns out to be identical (or under ``--dry-run``).
        That keeps an already-correct student's rows byte-for-byte
        untouched instead of churning them through a delete / insert cycle.
        """
        before = self._snapshot(student)
        with transaction.atomic():
            sync_credit_buckets_from_completions(student)
            after = self._snapshot(student)
            if dry_run or after == before:
                transaction.set_rollback(True)
        if after == before:
            return None
        return f"{self._format(before)} -> {self._format(after)}"

    @staticmethod
    def _snapshot(student: StudentRecord) -> dict[str, int]:
        return {
            row.code_prefix: row.earned_credits
            for row in StudentCreditBucketRecord.objects.filter(student=student)
        }

    @staticmethod
    def _format(buckets: dict[str, int]) -> str:
        if not buckets:
            return "(none)"
        return ", ".join(
            f"{prefix}={credits}" for prefix, credits in sorted(buckets.items())
        )

    def _report(
        self,
        *,
        scanned: int,
        skipped: int,
        skipped_unmatched: int,
        repaired: list[tuple[str, str]],
        failed: list[tuple[str, str]],
        dry_run: bool,
    ) -> None:
        verb = "would re-sync" if dry_run else "re-synced"
        summary = f"{verb} {len(repaired)} of {scanned} students"
        if dry_run:
            summary = f"{summary} (--dry-run, nothing written)"
        self.stdout.write(self.style.SUCCESS(summary))
        if skipped:
            self.stdout.write(
                f"  skipped {skipped} with no completed enrollment rows "
                f"(directly-seeded buckets left untouched)"
            )
        if skipped_unmatched:
            self.stdout.write(
                f"  skipped {skipped_unmatched} whose completed courses match "
                f"no current rule (buckets left untouched, not wiped)"
            )
        for student_id, change in repaired[:_MAX_DETAIL_LINES]:
            self.stdout.write(f"  {student_id}: {change}")
        if len(repaired) > _MAX_DETAIL_LINES:
            self.stdout.write(
                f"  ... and {len(repaired) - _MAX_DETAIL_LINES} more"
            )
        if failed:
            self.stdout.write(self.style.ERROR(
                f"  {len(failed)} students failed to re-sync "
                f"(their buckets are unchanged):"
            ))
            for student_id, reason in failed[:_MAX_DETAIL_LINES]:
                self.stdout.write(f"    {student_id}: {reason}")
            if len(failed) > _MAX_DETAIL_LINES:
                self.stdout.write(
                    f"    ... and {len(failed) - _MAX_DETAIL_LINES} more"
                )
