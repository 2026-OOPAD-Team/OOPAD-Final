"""Group E views — UC-11 / UC-12 / UC-13 / UC-15.

Owner: 黃以謙 + 張呈義 (UC-15 petition email)
"""
from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator
from django.db import transaction
from django.db.models import Avg, Count, F, Q
from django.http import HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse_lazy
from django.views import View

# ``resolve_authenticated_student`` is aliased so the call sites lower in
# this file stay stable. The helper centralises the rule that anonymous
# production traffic must not be served the first seeded student's data.
from apps.core import semester as current_semester
from apps.core.json_utils import safe_json_for_script
from apps.core.models import CourseRecord, StudentCourseEnrollmentRecord, StudentRecord
from apps.core.services import course_record_to_domain, live_enrollment_filter
from apps.core.term_schedule import current_term_index
from apps.core.views import MobileAwareView
from apps.core.views import (
    resolve_authenticated_student as _resolve_student,
)
from apps.reviews.models import GradeDistributionRecord, ReviewRecord, ReviewReport
from apps.reviews.services import (
    aggregate_ratings,
    grade_distribution_for,
    structured_sections,
    submit_course_rating,
    submit_structured_review,
    teacher_full_label,
)
from domain.core.student import Student
from domain.reviews.course_rating import SEMESTER_RE
from domain.reviews.grade_distribution import GradeDistribution
from domain.reviews.structured_review import SECTION_LABELS
from domain.tools.email_template import EmailTemplateGenerator

if TYPE_CHECKING:
    from django.http import HttpRequest


logger = logging.getLogger(__name__)

_DAY_LABELS = {1: "一", 2: "二", 3: "三", 4: "四", 5: "五", 6: "六", 7: "日"}

_SECTION_DISPLAY_LABELS = {
    "content": "授課內容",
    "teaching": "教學方式",
    "material": "教材",
    "homework": "作業考試",
    "grade": "評分佔比",
    "verdict": "總評",
}


def _student_to_domain(record: StudentRecord | None) -> Student | None:
    if record is None:
        return None
    return Student(
        student_id=record.student_id,
        name=record.name,
        department=record.department,
        grade=record.grade,
    )


def _timeslots_display(course) -> str:
    if not course.timeslots:
        return ""
    return "、".join(
        f"週{_DAY_LABELS.get(slot.day, slot.day)} 第 {slot.period} 節"
        for slot in course.timeslots
    )


class ReviewsFeedView(MobileAwareView):
    """UC-11 feed: courses ranked by aggregated 4-dim ratings.

    Paginated at 30 cards per page. Before pagination, the full catalog
    (~13k rows after the NTNU 113-1 import) produced a 26 MB HTML
    response. Keep the annotated queryset (Avg + Count) at the DB layer
    and slice via Django's Paginator.
    """

    template_name = "reviews/feed.html"
    PAGE_SIZE = 30

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)
        # One DB hit: per-course averages + review count. Surface courses
        # with reviews first so the landing page is not dominated by the
        # alphabetically-earliest 0-credit / 0-review service-learning
        # courses (codes 0000079, 0000080, ...). Among reviewed courses,
        # higher overall rating wins; ties fall back to course code.
        # Scope: only courses that actually have a review on file. The
        # full catalog (~13k rows) was previously bleeding through pages
        # 200+ as empty-rating placeholder cards. /search/ already covers
        # the unfiltered catalog; this feed is reviews-only by intent.
        # An explicit ``?include_all=1`` falls back to the full catalog
        # so the older UX is still reachable for QA / debugging.
        # B3: every aggregate below counts only visible reviews — a
        # moderated (is_hidden) review must not move a course's rating,
        # review count, or feed ranking.
        _visible = Q(reviewrecord__is_hidden=False)
        annotated = (
            CourseRecord.objects
            .select_related("teacher")
            .annotate(
                avg_rating=Avg("reviewrecord__rating", filter=_visible),
                avg_teaching=Avg("reviewrecord__teaching_quality", filter=_visible),
                avg_content=Avg("reviewrecord__content_depth", filter=_visible),
                avg_workload=Avg("reviewrecord__workload", filter=_visible),
                avg_grading=Avg("reviewrecord__grading_sweetness", filter=_visible),
                review_count=Count("reviewrecord", filter=_visible),
            )
            .order_by("-review_count", "-avg_rating", "code")
        )
        include_all = self.request.GET.get("include_all") == "1"
        if not include_all:
            annotated = annotated.filter(review_count__gt=0)

        paginator = Paginator(annotated, self.PAGE_SIZE)
        raw_page = self.request.GET.get("page")
        page_clamped = False
        try:
            page_obj = paginator.page(raw_page)
        except PageNotAnInteger:
            page_obj = paginator.page(1)
            # Treat non-numeric ?page=... as a clamp too, so the user
            # gets a hint that something was off.
            if raw_page is not None and raw_page != "":
                page_clamped = True
        except EmptyPage:
            # Out-of-range page numbers (e.g. ?page=999) fall back to the
            # last page rather than raising a 500, with a notice to the
            # user instead of silently jumping.
            last_page = paginator.num_pages or 1
            page_obj = paginator.page(last_page)
            page_clamped = True

        cards = []
        for r in page_obj.object_list:
            cards.append({
                "code": r.code,
                "name": r.display_name,
                "annotation": r.name_annotation,
                "teacher": teacher_full_label(r),
                "credits": r.credits,
                "category": r.get_category_display(),
                "rating_overall": round(r.avg_rating or 0, 1),
                "rating_teaching": round(r.avg_teaching or 0, 1),
                "rating_content": round(r.avg_content or 0, 1),
                "rating_workload": round(r.avg_workload or 0, 1),
                "rating_grading": round(r.avg_grading or 0, 1),
                "review_count": r.review_count,
                "capacity": r.capacity,
            })

        context["cards"] = cards
        context["page_obj"] = page_obj
        context["paginator"] = paginator
        context["total_count"] = paginator.count
        context["page_clamped"] = page_clamped
        context["include_all"] = include_all
        return context


class WantedBoardView(MobileAwareView):
    """UC-13 — courses students want but nobody has reviewed yet.

    Replaces the hardcoded "20 門 / 12 門更多" list with the real
    catalog: courses ranked by how many students currently enroll
    but with no ReviewRecord on file. The "wants" sub-prompt list
    from the mock is dropped — would need a new model to back it.

    Bounded to top 24 candidates via the queryset slice below, so no
    pagination is needed (response stays in the tens of KB even with
    a 13k-row catalog).
    """
    template_name = "reviews/wanted.html"

    def get_context_data(self, **kwargs):
        from django.db.models import Count, Q

        from apps.core.models import CourseRecord

        context = super().get_context_data(**kwargs)
        candidates = (
            CourseRecord.objects
            .select_related("teacher")
            .annotate(
                # Scoped to the current term: the board is meant to point
                # readers at courses people are sitting in NOW and cannot
                # find a review for. An all-time count ranks by historical
                # popularity instead, so a course nobody is taking this
                # term heads 徵求評價 while the term's real gaps sink. The
                # 人數 rendered next to it is the same numerator the
                # search card and the teacher dashboard print.
                live_enrolled=Count(
                    "enrollments",
                    filter=live_enrollment_filter(),
                ),
                review_count=Count(
                    "reviewrecord",
                    filter=Q(reviewrecord__is_hidden=False),
                ),
            )
            .filter(review_count=0)
            .order_by("-live_enrolled", "code")[:24]
        )
        rows = []
        for record in candidates:
            rows.append({
                "code": record.code,
                "name": record.display_name,
                "annotation": record.name_annotation,
                "teacher": record.teacher.name if record.teacher else "—",
                "credits": record.credits,
                "category": _wanted_category_label(record.category),
                "enrolled": record.live_enrolled,
                "capacity": record.capacity,
            })
        context["rows"] = rows
        context["total_count"] = len(rows)
        return context


def _wanted_category_label(category: str) -> str:
    return {"required": "必修", "elective": "選修", "ge": "通識"}.get(
        category, category or "—",
    )


class WriteReviewView(LoginRequiredMixin, MobileAwareView):
    """UC-11 / UC-13 review write form.

    GET renders the form with one of two modes (``mode=rating`` or
    ``mode=structured``). POST validates via the domain layer
    (``submit_course_rating`` / ``submit_structured_review``) and
    redirects back to the course detail page on success or re-renders
    with ``form_error`` on validation failure.

    One author holds one review per course: the persister is keyed on
    (course, author), so a second submission rewrites the row rather than
    appending to it. This form therefore doubles as the edit form, and it
    says so — it prefills from the existing review, announces that
    submitting replaces it, and labels the button 更新評價. A blank form
    over a stored review is how an author destroys ten minutes of prose
    without ever seeing it.

    Anonymous visitors are bounced to the login page — only an
    authenticated student can author a review, and we never want a
    bogus / spoofed ``course_code`` POST to silently 200.
    """

    template_name = "reviews/write.html"
    login_url = reverse_lazy("core:login")

    _DIM_LABELS = (
        ("teaching_quality", "教學品質"),
        ("content_depth", "課程內容"),
        ("workload", "負擔程度"),
        ("grading_sweetness", "給分甜度"),
    )

    @staticmethod
    def _existing_review(course_record, author_record) -> ReviewRecord | None:
        """Return the row a submission by this author would overwrite.

        Mirrors the lookup in ``apps.reviews.services`` exactly: same
        (course, author) key, same newest-first tiebreak, because rows
        written before the dedup guard existed can still be duplicated and
        ``.get()`` would 500 the form.
        """
        if course_record is None or author_record is None:
            return None
        return (
            ReviewRecord.objects
            .filter(course=course_record, author=author_record)
            .order_by("-id")
            .first()
        )

    def _existing_values(self, existing: ReviewRecord | None) -> dict[str, str]:
        """Flatten a stored review into the form's field-name space."""
        if existing is None:
            return {}
        values: dict[str, str] = {
            "semester": existing.semester,
            "body": existing.body,
        }
        for name, _label in self._DIM_LABELS:
            values[name] = str(getattr(existing, name))
        sections = structured_sections(existing)
        for label in SECTION_LABELS:
            values[f"section_{label}"] = sections[label]
        return values

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)
        code = self.request.GET.get("course") or self.kwargs.get("course_code", "")
        requested_mode = self.request.GET.get("mode")
        course_record = None
        self_review_blocked = False
        if code:
            # Resolve the course strictly: a bogus / typo'd code must 404
            # so the form can't be rendered against a nonexistent target.
            course_record = get_object_or_404(
                CourseRecord.objects.select_related("teacher"),
                code=code,
            )
            # A teacher writing a review on their own course is suspect
            # at best and a self-promotion vector at worst. Block at the
            # form-render step so the UI explains why the form is
            # disabled, and again at POST.
            if (
                course_record.teacher_id is not None
                and self.request.user.is_authenticated
                and course_record.teacher.email == self.request.user.username
            ):
                self_review_blocked = True
        context["course_annotation"] = (
            course_record.name_annotation if course_record else ""
        )

        # The review this form is about to overwrite, if there is one. The
        # self-review branch never reaches a usable form, and under pytest
        # ``_resolve_student`` falls back to the first seeded student for a
        # teacher account, so skip the lookup entirely in that case.
        existing = None
        if not self_review_blocked:
            existing = self._existing_review(
                course_record, _resolve_student(self.request),
            )
        existing_values = self._existing_values(existing)
        existing_has_sections = any(
            existing_values.get(f"section_{label}") for label in SECTION_LABELS
        )

        form_values = context.get("form_values") or {}
        # A POST bounce echoes the POST and nothing else: falling back to
        # the stored row there would re-check a radio the user had just
        # cleared and hide the reason their submission was rejected. Only a
        # fresh GET prefills from the existing review.
        values = form_values or existing_values

        # An untouched GET opens on the tab that holds the author's prose.
        # Landing a structured review on the rating tab is what let the six
        # sections be overwritten by a mode that never displayed them.
        mode = requested_mode or (
            "structured" if existing_has_sections else "rating"
        )

        # Pre-shape so the template can iterate without custom filters.
        dim_meta = [
            {
                "name": name,
                "label": label,
                "selected": values.get(name, ""),
            }
            for name, label in self._DIM_LABELS
        ]
        section_meta = [
            {
                "key": label,
                "label": _SECTION_DISPLAY_LABELS[label],
                "value": values.get(f"section_{label}", ""),
            }
            for label in SECTION_LABELS
        ]
        context.update({
            "course_code": code,
            "course": course_record,
            "mode": mode,
            # 1–5 only: a 0 "score" is indistinguishable from a missing
            # radio group, so the form no longer offers it (see post()).
            "score_choices": list(range(1, 6)),
            "dim_meta": dim_meta,
            "section_meta": section_meta,
            "semester_value": values.get("semester", current_semester.CODE),
            "body_value": values.get("body", ""),
            "existing_review": existing,
            "existing_has_sections": existing_has_sections,
            "form_error": context.get("form_error", "")
                or ("無法替自己授課的課程撰寫評價。" if self_review_blocked else ""),
            # Field-level message rendered directly under the 學期 input,
            # so a rejected semester points at the box to fix instead of
            # only showing a banner at the top of a long form.
            "semester_error": context.get("semester_error", ""),
            "self_review_blocked": self_review_blocked,
        })
        return context

    def post(self, request, *args, **kwargs):
        code = request.POST.get("course_code", "").strip()
        mode = request.POST.get("mode", "rating")
        course_record = get_object_or_404(
            CourseRecord.objects.select_related("teacher"),
            code=code,
        )
        # Same self-review block as on GET — defense in depth.
        if (
            course_record.teacher_id is not None
            and request.user.is_authenticated
            and course_record.teacher.email == request.user.username
        ):
            return self._rerender(
                request, code, mode,
                form_error="無法替自己授課的課程撰寫評價。",
            )
        student_record = _resolve_student(request)
        student_domain = _student_to_domain(student_record)
        if student_domain is None:
            return self._rerender(
                request, code, mode,
                form_error="找不到學生資料，請先登入或先建立學生記錄。",
            )

        try:
            tq = int(request.POST.get("teaching_quality", "0"))
            cd = int(request.POST.get("content_depth", "0"))
            wl = int(request.POST.get("workload", "0"))
            gs = int(request.POST.get("grading_sweetness", "0"))
        except (ValueError, TypeError):
            return self._rerender(
                request, code, mode,
                form_error="四維評分必須為 1–5 的整數。",
            )

        # The form labels the 4-dim rubric as required, but an untouched
        # radio group posts nothing and the "0" default above silently
        # published a bogus 0/0/0/0 review. Reject anything below 1 so a
        # missing dimension can't masquerade as a real score.
        if min(tq, cd, wl, gs) < 1:
            return self._rerender(
                request, code, mode,
                form_error="請完成 4 維評分（每項 1–5 分）。",
            )

        semester = request.POST.get("semester", "").strip()
        # ``ReviewRecord.semester`` is CharField(max_length=16). SQLite
        # truncates nothing and stores anything, but production Postgres
        # raises DataError on the INSERT and the student loses the whole
        # review. Reject the malformed value here, before the write, and
        # bounce back with everything they typed still in the form.
        # (An empty semester keeps falling through to the domain, which
        # already reports it as required.)
        if semester and not SEMESTER_RE.match(semester):
            return self._rerender(
                request, code, mode,
                form_error="學期格式有誤，請修正後再送出。",
                semester_error="請使用「113-1」格式：3 碼學年度加上學期別 1–3。",
            )

        is_anonymous_flag = request.POST.get("is_anonymous", "1") not in ("0", "false", "no")
        try:
            if mode == "structured":
                sections = {
                    label: request.POST.get(f"section_{label}", "").strip()
                    for label in SECTION_LABELS
                }
                submit_structured_review(
                    course_record=course_record,
                    author=student_domain,
                    author_record=student_record,
                    semester=semester,
                    teaching_quality=tq,
                    content_depth=cd,
                    workload=wl,
                    grading_sweetness=gs,
                    sections=sections,
                    is_anonymous=is_anonymous_flag,
                )
            else:
                body = request.POST.get("body", "").strip()
                # A CourseRating carries no sections, and the persister
                # rewrites the whole row, so a rating-mode submit used to
                # blank the six structured sections — prose the rating tab
                # never displays. Snapshot what survives, write, restore.
                carried = self._sections_to_carry(course_record, student_record)
                with transaction.atomic():
                    submit_course_rating(
                        course_record=course_record,
                        author=student_domain,
                        author_record=student_record,
                        semester=semester,
                        teaching_quality=tq,
                        content_depth=cd,
                        workload=wl,
                        grading_sweetness=gs,
                        body=body,
                        is_anonymous=is_anonymous_flag,
                    )
                    self._restore_sections(course_record, student_record, carried)
        except ValueError as exc:
            return self._rerender(request, code, mode, form_error=str(exc))

        return HttpResponseRedirect(f"/reviews/{code}/")

    def _sections_to_carry(self, course_record, student_record) -> dict[str, str]:
        """Structured prose a rating-mode submit must not destroy.

        Carries the stored sections forward verbatim and deliberately
        ignores the ``section_*`` fields the POST contains. Both panes live
        in one form, so those fields arrive on every submit regardless of
        mode, but only ``mode=structured`` runs them through
        ``StructuredReview.validate`` (verdict length, per-section size
        cap). Trusting them here would let a rating-mode POST publish
        unvalidated, unbounded section text. Sections stay editable in the
        mode that owns and displays them; the rating pane says so.
        """
        existing = self._existing_review(course_record, student_record)
        if existing is None:
            return {}
        stored = existing.sections or {}
        return {
            label: stored[label]
            for label in SECTION_LABELS
            if stored.get(label)
        }

    def _restore_sections(
        self, course_record, student_record, carried: dict[str, str],
    ) -> None:
        if not carried:
            return
        row = self._existing_review(course_record, student_record)
        if row is None:
            # Unreachable in practice (the write above just created or
            # updated this row); log rather than fail silently if the
            # lookup and the persister ever drift apart.
            logger.warning(
                "sections not carried: no review row for course=%s author=%s",
                course_record.code,
                getattr(student_record, "student_id", None),
            )
            return
        if row.sections == carried:
            return
        row.sections = carried
        row.save(update_fields=["sections"])
        logger.info(
            "structured sections carried across a rating-mode submit "
            "course=%s author=%s review=%s",
            course_record.code,
            getattr(student_record, "student_id", None),
            row.pk,
        )

    def _rerender(
        self,
        request,
        code: str,
        mode: str,
        *,
        form_error: str,
        semester_error: str = "",
    ):
        # Form values are kept so the user does not have to retype after
        # bouncing off a validation error.
        form_values = {k: v for k, v in request.POST.items() if k != "csrfmiddlewaretoken"}
        self.request = request
        self.kwargs = {"course_code": code}
        context = self.get_context_data(
            form_error=form_error,
            form_values=form_values,
            semester_error=semester_error,
        )
        context["mode"] = mode
        return self.render_to_response(context)


class ReviewHelpfulView(View):
    """POST /reviews/helpful/<id>/ — mark a review as 有幫助 (UC-13).

    JSON endpoint consumed by the 👍 button on the course detail page.
    Login is required; anonymous callers get a 403 JSON body (a login
    redirect would be swallowed silently by ``fetch``). One vote per
    review per session: voted ids are tracked in the session, so a
    second click returns the current count without incrementing.
    """

    def post(self, request, review_id: int):
        if not request.user.is_authenticated:
            return JsonResponse(
                {"ok": False, "error": "請先登入後再標記有幫助。"},
                status=403,
            )
        review = get_object_or_404(ReviewRecord, pk=review_id)
        voted_ids = request.session.get("helpful_voted_review_ids", [])
        if review_id in voted_ids:
            return JsonResponse({
                "ok": True,
                "helpful": review.helpful,
                "already_voted": True,
            })
        # F() expression keeps the increment atomic under concurrency.
        ReviewRecord.objects.filter(pk=review_id).update(helpful=F("helpful") + 1)
        review.refresh_from_db(fields=["helpful"])
        request.session["helpful_voted_review_ids"] = [*voted_ids, review_id]
        return JsonResponse({
            "ok": True,
            "helpful": review.helpful,
            "already_voted": False,
        })


class ReviewReportView(View):
    """POST /reviews/report/<id>/ — flag a review for moderation (B3).

    JSON endpoint consumed by the 檢舉 button on the course detail page.
    Only an authenticated student may report: anonymous callers get a
    403 JSON body (a login redirect would be swallowed silently by
    ``fetch``), matching ReviewHelpfulView. Repeat reports are
    idempotent via ``get_or_create`` on the (review, reporter) unique
    pair, so a second click returns ``already_reported`` instead of a
    500 from the constraint. Filing a report never hides the review;
    that stays a manual admin decision.
    """

    def post(self, request, review_id: int):
        if not request.user.is_authenticated:
            return JsonResponse(
                {"ok": False, "error": "請先登入後再檢舉評價。"},
                status=403,
            )
        student = _resolve_student(request)
        if student is None:
            return JsonResponse(
                {"ok": False, "error": "找不到學生資料，無法檢舉。"},
                status=403,
            )
        review = get_object_or_404(ReviewRecord, pk=review_id)
        reason = (request.POST.get("reason") or "").strip()[:255]
        _report, created = ReviewReport.objects.get_or_create(
            review=review,
            reporter=student,
            defaults={"reason": reason},
        )
        return JsonResponse({
            "ok": True,
            "already_reported": not created,
            "message": (
                "已檢舉，待管理員審核。" if created else "你已經檢舉過這則評價。"
            ),
        })


class CourseDetailView(MobileAwareView):
    """P15: course detail — UC-11 ratings, UC-12 grades, UC-13 reviews list,
    UC-15 petition modal.

    Owner: 黃以謙 + 張呈義
    """

    template_name = "reviews/course_detail.html"

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)
        # ``live_enrolled`` is annotated onto the lookup rather than
        # counted separately: one query, and one shared definition of
        # which rows hold a seat. Scoped to the current term because the
        # header renders it as 「N / M 人」 over ``CourseRecord.capacity``,
        # a per-term number. Counting every term showed 4 / 2 on a
        # capacity-2 course while the search card for the same course
        # showed 0 / 2, and the figure only stayed plausible for as long
        # as no student had rows from a finished term.
        course_record = get_object_or_404(
            CourseRecord.objects
            .select_related("teacher")
            .annotate(live_enrolled=Count(
                "enrollments", filter=live_enrollment_filter(),
            )),
            code=kwargs["course_code"],
        )
        # One index answers for both halves of the header line: the
        # meeting times (through the domain object) and the room. Reading
        # the room off ``course_record`` instead printed this term's hours
        # next to whatever room the catalog row was last written with —
        # 1857 of the 2160 offered codes in 115-1 disagree.
        schedule_index = current_term_index([course_record])
        course = course_record_to_domain(course_record, index=schedule_index)
        # 通識 admission-cohort note (empty for most courses) — the page
        # header shows the clean name and hovers this.
        context["course_annotation"] = course_record.name_annotation

        enrolled_count = course_record.live_enrolled

        # B3: moderated (is_hidden) reviews must not appear in the list
        # nor feed the 4-dim aggregate / radar below.
        review_records = list(
            ReviewRecord.objects
            .filter(course=course_record, is_hidden=False)
            .order_by("-id")
        )
        # UC-11 4-dim aggregate (drives radar + sidebar) + UC-12 grade dist.
        rating_aggregate = aggregate_ratings(review_records)
        grade_rows = grade_distribution_for(course_record)
        latest_grade = grade_rows[0] if grade_rows else None

        # Each review is rendered as 6 sections (UC-13) when sections is
        # populated, else as a plain body (UC-11). Pre-compute both forms
        # so the template can branch cleanly without per-row logic.
        review_view_models = []
        for record in review_records:
            sections = structured_sections(record)
            has_sections = any(sections.values())
            review_view_models.append({
                "id": record.id,
                "semester": record.semester,
                "rating": record.rating,
                "teaching_quality": record.teaching_quality,
                "content_depth": record.content_depth,
                "workload": record.workload,
                "grading_sweetness": record.grading_sweetness,
                "helpful": record.helpful,
                "body": record.body,
                "created_label": record.created_label,
                "has_sections": has_sections,
                "sections": [
                    {"key": k, "label": _SECTION_DISPLAY_LABELS[k], "text": sections[k]}
                    for k in SECTION_LABELS if sections[k]
                ],
            })

        student_record = _resolve_student(self.request)
        student_dict = {
            "name": student_record.name if student_record else "",
            "student_id": student_record.student_id if student_record else "",
            "department": student_record.department if student_record else "",
        }

        generator = EmailTemplateGenerator()
        templates = [
            {"name": tpl.name, "subject": tpl.subject, "body": tpl.body}
            for tpl in generator.get_predefined_templates()
        ]

        # Mirror the planner email view: real-catalog teachers carry a
        # synthetic ``<sha1>@scraped.<school>.edu.tw`` placeholder minted
        # by import_data when the real address isn't published. Blank it
        # so petition.js shows its "信箱缺漏" notice instead of opening a
        # mailto draft addressed to a dead hash address.
        teacher_email = course.teacher.email or ""
        if "@scraped." in teacher_email:
            teacher_email = ""

        petition_config = {
            "modalId": "petitionModal",
            "openBtnId": "open-petition-btn",
            "editorId": "email-body-editor",
            "charCountId": "char-count",
            "copyBtnId": "copy-petition-btn",
            "sendBtnId": "send-petition-btn",
            "tabClass": ".template-tab",
            "maxChars": generator.MAX_CHARS,
            "data": {
                "teacherEmail": teacher_email,
                "teacherName": course.teacher.name,
                "courseName": course.name,
                "courseCode": course.code,
                "studentName": student_dict["name"] or "[您的姓名]",
                "studentId": student_dict["student_id"] or "[您的學號]",
                "studentDept": student_dict["department"] or "[您的系所]",
            },
        }

        # Hydrate each ORM row into a GradeDistribution value object and
        # delegate chart shape to it so the view stays free of label /
        # rounding logic that belongs in the domain.
        dist_json = safe_json_for_script({
            row["year"]: GradeDistribution.from_row(row).to_chart_dict()
            for row in grade_rows
        })

        context.update({
            "course": course,
            "course_record": course_record,
            "course_classroom": schedule_index.classroom_for(course_record),
            "timeslots_display": _timeslots_display(course),
            "enrolled_count": enrolled_count,
            "rating_aggregate": rating_aggregate,
            "review_count": rating_aggregate["sample_size"],
            "review_view_models": review_view_models,
            "grade_rows": grade_rows,
            "latest_grade": latest_grade,
            "dist_json": dist_json,
            "templates": templates,
            "student": student_dict,
            "max_chars": generator.MAX_CHARS,
            "petition_config": petition_config,
        })
        return context
