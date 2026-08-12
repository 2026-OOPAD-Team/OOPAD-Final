"""Group H views.

Owner: 周星瑀
"""
import html
import json
import logging
import re
from collections import Counter

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import NON_FIELD_ERRORS
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import get_object_or_404

from apps.core import semester as current_semester
from apps.core.models import (
    CourseRecord,
    StudentCourseEnrollmentRecord,
    SyllabusAnnouncementRecord,
    TeacherRecord,
)
from apps.core.services import get_period_window
from apps.core.term_schedule import (
    SOURCE_CATALOG,
    effective_schedule,
    slot_keys,
    sync_teacher_override,
)
from apps.core.views import MobileAwareView
from apps.reviews.models import GradeDistributionRecord, ReviewRecord
from apps.reviews.services import aggregate_ratings
from apps.teacher.forms import (
    CourseCreateForm,
    CourseEditForm,
    SyllabusAnnouncementForm,
    TimeslotValidationError,
    period_int_to_code,
    timeslots_to_grid,
    validate_timeslots_json,
)
from domain.teacher.syllabus_update import SyllabusUpdate
from domain.teacher.teacher_portal import TeacherPortal

logger = logging.getLogger(__name__)

# Keep a module-local alias so the rest of the file reads naturally;
# centralised in ``apps.core.semester`` so we only update one constant
# at term rollover.
_CURRENT_SEMESTER = current_semester.CODE

# Shared filter for every "how many students are on this course" count in
# this file. Course-level counts are current-term only: they are rendered
# against ``CourseRecord.capacity`` (a per-term number) and they drive the
# 公告 recipient count, which is about who is being taught NOW. Counting
# every term made a course that still had seats read as 60/50 and told the
# teacher the announcement would reach students who graduated years ago.
_LIVE_ENROLLMENT_FILTER = Q(
    enrollments__semester=_CURRENT_SEMESTER,
    enrollments__status__in=[
        StudentCourseEnrollmentRecord.Status.PLANNED,
        StudentCourseEnrollmentRecord.Status.ENROLLED,
    ],
)

# Synthetic email suffix produced by ``tools.scrapers`` when the NTNU
# course page does not expose a real address. Treat these as missing in
# any user-facing display so the dashboard does not leak the
# ``<sha1>@scraped.ntnu.edu.tw`` placeholder to teachers.
_SCRAPED_EMAIL_SUFFIX = "@scraped.ntnu.edu.tw"


def _public_email(email: str) -> str:
    """Hide the synthetic scraper placeholder; pass real emails through."""
    if not email or email.endswith(_SCRAPED_EMAIL_SUFFIX):
        return ""
    return email


def _category_zh(category: str) -> str:
    return {"required": "必修", "elective": "選修", "ge": "通識"}.get(
        category, category or "—",
    )


def _resolve_current_teacher(request) -> TeacherRecord | None:
    """Return the ``TeacherRecord`` for the logged-in teacher (or None).

    The login flow stores ``username == TeacherRecord.email`` for teacher
    accounts (see ``seed_data._seed_users``), so we just look that up.
    Falling back to ``None`` lets callers raise 404 / redirect rather
    than crashing on anonymous traffic.
    """
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return None
    return TeacherRecord.objects.filter(email=user.username).first()


class TeacherOnlyMixin(LoginRequiredMixin):
    """Reject anonymous traffic and stash ``self.teacher`` for child views.

    A logged-in user without a matching ``TeacherRecord`` row (e.g. a
    student who guesses the URL) gets a 404 — we deliberately don't say
    ``Forbidden`` so the page existence isn't leaked.
    """

    login_url = "/login/"

    def dispatch(self, request, *args, **kwargs):
        self.teacher = _resolve_current_teacher(request)
        if self.teacher is None:
            raise Http404("No teacher record for current user.")
        return super().dispatch(request, *args, **kwargs)


def _get_owned_course_or_404(teacher: TeacherRecord, course_code: str) -> CourseRecord:
    """Return the course only if it belongs to ``teacher`` — else 404.

    Stops an authenticated teacher from editing courses they don't own.
    """
    return get_object_or_404(CourseRecord, code=course_code, teacher=teacher)


_DEFAULT_DESCRIPTION = "## 課程目標\n\n請輸入課程目標、先修課程、教科書與評分方式。"


def _course_form_values(course: CourseRecord | None) -> dict[str, str]:
    """Initial values for every input on the edit/create form.

    The template reads everything through ``form_values`` so a failed
    POST can re-render with the submitted ``request.POST`` (preserving
    the teacher's input) without a second code path in the markup.
    """
    if course is None:
        return {
            "code": "",
            "name": "",
            "english_name": "",
            "credits": "3",
            "classroom": "",
            "capacity": "0",
            "reserved_capacity": "0",
            "external_capacity": "0",
            "add_rule": "不接受加簽",
            "contact_email": "",
            "office": "",
            "office_hours": "",
            "applicable_weeks": "1-18",
            "description": _DEFAULT_DESCRIPTION,
            "category": "elective",
        }
    return {
        "code": course.code,
        "name": course.name,
        "english_name": course.english_name,
        "credits": str(course.credits),
        "category": course.category,
        "classroom": course.classroom,
        "capacity": str(course.capacity),
        "reserved_capacity": str(course.reserved_capacity),
        "external_capacity": str(course.external_capacity),
        "add_rule": course.add_rule or "不接受加簽",
        "contact_email": course.contact_email,
        "office": course.office,
        "office_hours": course.office_hours,
        "applicable_weeks": course.applicable_weeks or "1-18",
        "description": course.description,
    }


# Headline shown above the per-field list when the course form fails
# validation. The old code had no validation layer at all: bad input
# either 500ed on Postgres or was silently truncated by SQLite.
_VALIDATION_ERROR_MESSAGE = "課程資料驗證未通過，請修正下列欄位後再送出。"

# Same idea for the UC-19 announcement editor, which had no validation
# layer at all: an over-length or crafted value redirected as if it had
# been published (SQLite) or 500ed on Postgres.
_ANNOUNCEMENT_ERROR_MESSAGE = "公告資料驗證未通過，請修正下列欄位後再送出。"


def _flatten_form_errors(form) -> tuple[dict[str, str], list[str]]:
    """Split form errors into a per-field map and a labelled summary.

    The edit template hand-writes every input (there is no ``{{ form }}``
    render), so it needs the messages keyed by field name for the inline
    hints plus a ready-to-print 「標籤：訊息」 list for the alert box.

    Non-field errors (``clean()`` failures, model ``validate_unique``)
    are keyed ``__all__``, which has no form field and therefore no
    label. They go into the summary on their own instead of being
    labelled with the raw key and hung off an input the template does
    not render.
    """
    field_errors: dict[str, str] = {}
    summary: list[str] = []
    for name, messages in form.errors.items():
        message = " ".join(messages)
        if name == NON_FIELD_ERRORS:
            summary.append(message)
            continue
        field_errors[name] = message
        field = form.fields.get(name)
        label = field.label if field is not None and field.label else name
        summary.append(f"{label}：{message}")
    return field_errors, summary


def _course_form_payload(post, defaults: dict[str, str]) -> dict[str, str]:
    """Read the course fields out of ``request.POST`` with fallbacks.

    ``defaults`` supplies the value for a key the POST omits — the edit
    form disables / hides some inputs, and "absent" has always meant
    "keep what is stored" rather than "clear it".
    """
    return {field: post.get(field, default) for field, default in defaults.items()}


def _notify_course_updated(course_record: CourseRecord) -> None:
    """UC-18 main-flow step 3 — tell enrolled students the course changed.

    Reuses the UC-19 Subject → Observer chain (same path as
    ``SyllabusView.post``) so the auto-generated announcement lands in
    the ``SyllabusAnnouncementRecord`` feed that the student-facing
    notifications page already reads.
    """
    from apps.teacher.services import DjangoAnnouncementObserver

    syllabus_update = SyllabusUpdate()
    syllabus_update.attach(DjangoAnnouncementObserver(notify_target="enrolled"))
    syllabus_update.publish(
        course=course_record,
        changes={
            "change_type": "material",
            "content": f"課程資訊已更新（{course_record.name}）：請查看最新的課程內容。",
            "channels": ["app"],
        },
    )


# ---------------------------------------------------------------------------
# Keyword cloud for UC-20 — extract frequent terms from review bodies.
# ---------------------------------------------------------------------------
# Stopwords are terms too generic to carry signal in the cloud — without
# the filter the display drowns in 課程 / 老師 / 學生-style noise. jieba
# segmentation also surfaces function words (一個 / 我們 / 但是), so those
# are blacklisted as well.
_CLOUD_STOPWORDS: frozenset[str] = frozenset({
    "課程", "老師", "教授", "學生", "本課", "這門", "建議", "覺得",
    "可以", "需要", "比較", "不過", "如果", "因為", "所以",
    "一個", "我們", "你們", "他們", "自己", "但是", "沒有", "真的",
    "很多", "很大", "就是", "還是",
})
# A keyword must be entirely 2-4 CJK chars — drops punctuation, latin
# tokens, and single-char fillers that jieba emits alongside real words.
_CLOUD_TOKEN_RE = re.compile(r"[一-鿿]{2,4}")


def _extract_review_keywords(
    reviews: list[ReviewRecord], top_k: int = 10,
) -> list[dict]:
    """Segment review bodies with jieba and count the top-k keywords.

    Returns ``[{"text": ..., "count": ...}, ...]`` ordered by count desc.
    Each body goes through ``jieba.cut`` (default mode) so tokens fall on
    real word boundaries — the previous regex findall chopped fixed 2-4
    char windows, mangling e.g. 做一個完整系統 into 做一個完 + 整系統.
    Only tokens that are entirely 2-4 CJK chars survive, and
    ``_CLOUD_STOPWORDS`` filters function words with no cloud signal.
    """
    # Local import: jieba builds its prefix dict on first use (~1s); the
    # module stays cached afterwards so only the first dashboard render
    # (or test) pays the cost.
    import jieba

    counter: Counter[str] = Counter()
    for review in reviews:
        body = (review.body or "").strip()
        if not body:
            continue
        for token in jieba.cut(body):
            if _CLOUD_TOKEN_RE.fullmatch(token) is None:
                continue
            if token in _CLOUD_STOPWORDS:
                continue
            counter[token] += 1
    return [
        {"text": text, "count": count}
        for text, count in counter.most_common(top_k)
    ]


class TeacherDashboardView(TeacherOnlyMixin, MobileAwareView):  # UC-20
    template_name = "teacher/dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        portal = TeacherPortal()
        teacher_record = self.teacher
        context["teacher_record"] = teacher_record
        # ``teacher_email_display`` is the email value the template should
        # render directly. The raw ``teacher_record.email`` may be the
        # synthetic scraper placeholder (``<sha1>@scraped.ntnu.edu.tw``)
        # which leaks an implementation detail to teachers.
        context["teacher_email_display"] = _public_email(teacher_record.email)

        owned_courses = CourseRecord.objects.filter(teacher=teacher_record)
        owned_course_ids = list(owned_courses.values_list("id", flat=True))

        review_records = (
            ReviewRecord.objects
            # B3: moderated reviews are excluded from the teacher's
            # stats the same as from every student-facing surface.
            .filter(course_id__in=owned_course_ids, is_hidden=False)
            .select_related("course")
            .order_by("-id")
        )
        reviews = list(review_records)
        grade_records = list(
            GradeDistributionRecord.objects
            .filter(course_id__in=owned_course_ids)
            .order_by("year")
        )

        review_statistics = portal.get_course_review_statistics(reviews)
        grade_trend = portal.get_grade_trend(grade_records)

        latest_grade = grade_trend[-1] if grade_trend else None
        first_grade = grade_trend[0] if grade_trend else None

        context["review_records"] = review_records
        context["review_count"] = review_records.count()
        context["review_statistics"] = review_statistics
        context["review_statistics_percent"] = {
            key: int(value / 5 * 100)
            for key, value in review_statistics.items()
        }
        context["grade_trend"] = grade_trend
        context["term_count"] = len(grade_trend)
        # 教學趨勢 card — share of A-or-better grades per term, computed
        # from the same real ``grade_trend`` data (the template used to
        # ship a fixed SVG sparkline with invented 2018–2024 values).
        context["teaching_trend"] = [
            {
                "year": grade["year"],
                "a_total_percent": int(
                    round((grade["a_plus_rate"] + grade["a_rate"]) * 100),
                ),
            }
            for grade in grade_trend
        ]
        context["latest_a_plus_percent"] = (
            int(latest_grade["a_plus_rate"] * 100)
            if latest_grade
            else 0
        )
        context["first_a_plus_percent"] = (
            int(first_grade["a_plus_rate"] * 100)
            if first_grade
            else 0
        )
        # Overall headline == the explicit ``ReviewRecord.rating`` average,
        # the single canonical basis every student surface uses (reviews
        # feed, course detail, search card). The retired
        # (teaching+content+grading)/3 composite disagreed with the public
        # course page by up to ~1.0 for the same course. ``reviews`` is
        # already the is_hidden=False set, so moderated reviews are excluded.
        context["overall_rating"] = aggregate_ratings(reviews)["overall"]
        context["overall_rating_int"] = round(context["overall_rating"])

        # Real summary: how many courses am I teaching this semester and
        # how many credits do they total?
        current_courses = owned_courses
        context["current_course_count"] = current_courses.count()
        context["total_credits"] = sum(
            c.credits for c in current_courses
        )

        # Per-course-term breakdown over the teacher's own courses only.
        reviews_by_course: dict[int, list[ReviewRecord]] = {}
        for review in reviews:
            reviews_by_course.setdefault(review.course_id, []).append(review)
        live_enrolled_by_course = dict(
            CourseRecord.objects
            .filter(id__in=owned_course_ids)
            .annotate(
                live_enrolled=Count("enrollments", filter=_LIVE_ENROLLMENT_FILTER),
            )
            .values_list("id", "live_enrolled"),
        )

        term_records = []
        for grade_record in (
            GradeDistributionRecord.objects
            .filter(course_id__in=owned_course_ids)
            .select_related("course")
            .order_by("-year", "course__code")
        ):
            course = grade_record.course
            course_reviews = reviews_by_course.get(course.id, [])
            review_count = len(course_reviews)
            average_rating = (
                round(sum(r.rating for r in course_reviews) / review_count, 1)
                if review_count else 0
            )
            average_workload = (
                round(sum(r.workload for r in course_reviews) / review_count, 1)
                if review_count else 0
            )
            enrolled_count = live_enrolled_by_course.get(course.id, 0)
            term_records.append(
                {
                    "term": grade_record.year,
                    "name": course.name,
                    "code": course.code,
                    "students": f"{enrolled_count}/{course.capacity}",
                    "rating": average_rating,
                    "aplus": int(grade_record.a_plus_rate * 100),
                    "load": average_workload,
                    "current": grade_record.year == _CURRENT_SEMESTER,
                }
            )

        context["term_records"] = term_records
        context["opened_course_count"] = len(term_records)
        context["current_opened_course_count"] = sum(
            1 for term in term_records if term["current"]
        )

        # UC-20 keyword cloud — replaces the previous hardcoded
        # "講解清楚 ×84 / 重點分明 ×60 / ..." block.
        context["review_keywords"] = _extract_review_keywords(reviews)
        return context

class TeacherProfileView(MobileAwareView):  # supporting (public)
    """Teacher detail page — header card + ratings + course list.

    Replaces the hardcoded "林軒田 4.6/5 238 評論" mock with the real
    teacher row (looked up by PK via the URL kwarg). Anonymous
    viewers can see this page — it's a public profile — so we don't
    inherit from TeacherOnlyMixin.
    """
    template_name = "teacher/profile.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        teacher_id = self.kwargs.get("teacher_id")

        teacher = None
        if teacher_id:
            try:
                teacher = TeacherRecord.objects.filter(pk=int(teacher_id)).first()
            except (TypeError, ValueError):
                teacher = None
            if teacher is None:
                teacher = TeacherRecord.objects.filter(email=teacher_id).first()

        if teacher is None:
            context["available"] = False
            return context

        owned_courses = list(
            CourseRecord.objects
            .filter(teacher=teacher)
            .order_by("code")
        )
        reviews = list(
            ReviewRecord.objects
            # B3: hidden reviews excluded from the public profile stats.
            .filter(course__in=owned_courses, is_hidden=False)
            .select_related("course")
            .order_by("-id")
        )
        review_count = len(reviews)

        portal = TeacherPortal()
        review_statistics = portal.get_course_review_statistics(reviews)
        # Same canonical basis as the dashboard and every student surface:
        # the explicit ``ReviewRecord.rating`` average (is_hidden excluded).
        # The per-course rows below already averaged ``rating``, so this
        # also removes the single-page contradiction where the headline
        # used the (teaching+content+grading)/3 composite.
        overall_rating = aggregate_ratings(reviews)["overall"]
        grade_records = list(
            GradeDistributionRecord.objects
            .filter(course__in=owned_courses)
            .order_by("-year")
        )
        latest_a_plus = (
            int(grade_records[0].a_plus_rate * 100)
            if grade_records else 0
        )
        avg_workload = (
            round(sum(r.workload for r in reviews) / review_count, 1)
            if review_count else 0
        )

        course_rows = []
        for course in owned_courses:
            course_reviews = [r for r in reviews if r.course_id == course.id]
            avg_r = (
                round(sum(r.rating for r in course_reviews) / len(course_reviews), 1)
                if course_reviews else 0
            )
            course_rows.append({
                "code": course.code,
                "name": course.name,
                "credits": course.credits,
                "category": _category_zh(course.category),
                "review_count": len(course_reviews),
                "avg_rating": avg_r,
            })

        context["available"] = True
        context["teacher"] = teacher
        context["teacher_email_display"] = _public_email(teacher.email)
        context["overall_rating"] = overall_rating
        context["review_count"] = review_count
        context["latest_a_plus_pct"] = latest_a_plus
        context["avg_workload"] = avg_workload
        context["statistics_percent"] = {
            k: int(v / 5 * 100) for k, v in review_statistics.items()
        }
        context["course_rows"] = course_rows
        context["recent_reviews"] = [
            {
                "course_name": r.course.name,
                "course_code": r.course.code,
                "rating": r.rating,
                "body": r.body[:140] + ("…" if len(r.body) > 140 else ""),
                "is_anonymous": r.is_anonymous,
            }
            for r in reviews[:5]
        ]
        return context


def _merge_slot_metadata(
    new_slots: list[dict],
    original_slots: list,
    *,
    school: str,
) -> list[dict]:
    """Re-attach extended metadata to a validated timeslot list.

    ``validate_timeslots_json`` returns bare canonical slots, but stored
    rows may carry wall-clock metadata (``period_code`` / ``school`` /
    ``start_time`` / ``end_time`` — written by ``import_data``). A slot
    the teacher kept selected must not lose that metadata just because
    the grid round-tripped it through ``{d, p}``; slots that match an
    original (day, period) therefore reuse the original dict verbatim.
    Genuinely new slots get wall-clock data from SchoolPeriodSchedule
    when a row exists, else stay bare ``{day, period}``.
    """
    original_by_key: dict[tuple, dict] = {}
    for entry in original_slots or []:
        if isinstance(entry, dict) and "day" in entry and "period" in entry:
            original_by_key.setdefault((entry["day"], entry["period"]), entry)

    merged: list[dict] = []
    for slot in new_slots:
        original = original_by_key.get((slot["day"], slot["period"]))
        if original is not None:
            merged.append(dict(original))
        else:
            merged.append(_with_wall_clock(slot, school))
    return merged


def _with_wall_clock(slot: dict, school: str) -> dict:
    """Enrich a bare canonical slot with wall-clock fields if known.

    CourseRecord has no campus column, so we query the default campus
    (``""``); ``get_period_window`` already falls back to it anyway.
    Missing schedule rows leave the slot bare rather than fabricating
    times.
    """
    code = period_int_to_code(slot["period"])
    window = get_period_window(school, "", code) if code else None
    if window is None:
        return slot
    start, end = window
    return {
        **slot,
        "period_code": code,
        "school": school,
        "start_time": start.strftime("%H:%M"),
        "end_time": end.strftime("%H:%M"),
    }


class EditCourseView(TeacherOnlyMixin, MobileAwareView):  # UC-18
    template_name = "teacher/edit.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        course_record = _get_owned_course_or_404(
            self.teacher, self.kwargs["course_code"],
        )

        context["course"] = course_record
        context["course_code"] = course_record.code
        context["semester_label"] = _CURRENT_SEMESTER
        # Show the schedule the STUDENTS see this term, not the catalog
        # row: those differ whenever the term's own offering carries the
        # meeting times (which is the normal case after a rollover), and
        # a form pre-filled with last year's grid invites the teacher to
        # "correct" their class back to a time nobody is teaching. The
        # room is pre-filled from the SAME resolved schedule as the grid,
        # never from the catalog row on its own — a page showing this
        # term's hours next to another term's room is the one state
        # ``apps.core.term_schedule`` exists to prevent, and it is what
        # the teacher would then be asked to confirm.
        schedule = effective_schedule(course_record)
        form_values = _course_form_values(course_record)
        form_values["classroom"] = schedule.classroom
        context["form_values"] = form_values
        # Both fields are pre-filled with values the teacher never typed
        # whenever the term's own data answered, so the form says where
        # they came from. ``post`` treats them as "not edited" for
        # exactly as long as they come back unchanged.
        context["schedule_from_term"] = schedule.source != SOURCE_CATALOG
        # The template feeds this straight into TimeSlotGrid, which only
        # understands the ``{d, p}`` shape — stored slots are canonical
        # ``{day, period}`` so they must be converted or the grid shows
        # nothing (the prod bug where existing slots never rendered).
        context["timeslots_json"] = json.dumps(
            timeslots_to_grid(list(schedule.timeslots)),
        )
        return context

    def _form_error(self, request, message: str, *, form=None, **kwargs):
        """Re-render the edit form with the teacher's input and an error.

        A plain-text 400 (or a Postgres ``DataError`` 500) threw the
        whole edit away; the teacher gets their values back instead.
        """
        context = self.get_context_data(**kwargs)
        context["form_values"] = request.POST
        context["form_error"] = message
        field_errors, summary = (
            _flatten_form_errors(form) if form is not None else ({}, [])
        )
        context["form_field_errors"] = field_errors
        context["form_error_items"] = summary
        raw_timeslots = request.POST.get("timeslots")
        if raw_timeslots is not None:
            context["timeslots_json"] = raw_timeslots
        return self.render_to_response(context)

    def post(self, request, *args, **kwargs):
        course_record = _get_owned_course_or_404(
            self.teacher, self.kwargs["course_code"],
        )

        # What the edit page put in front of the teacher: this term's
        # schedule, which is the catalog row only when nothing else
        # answered. Both halves of the form are compared against it
        # below, because a value that comes back exactly as rendered is
        # not an edit — it is the teacher agreeing with the imported
        # data, and it must reach neither the catalog row nor the
        # students' notification feed.
        rendered = effective_schedule(course_record)

        # Validate the timeslots blob *before* mutating the row — a bad
        # JSON shape used to be silently swallowed (the row was saved
        # with the previous list), which masked client-side bugs and
        # let malformed dicts leak into ``CourseRecord.timeslots``.
        raw_timeslots = request.POST.get("timeslots")
        if raw_timeslots is None:
            # The edit form disables the hidden ``timeslots`` input while
            # the grid matches its baseline, so "field absent" means
            # "grid untouched" — keep the stored slots (and their
            # wall-clock metadata) exactly as they are. What the
            # untouched grid was showing is this term's schedule rather
            # than the catalog row: editing only the classroom must not
            # silently re-file the meeting times.
            timeslots = course_record.timeslots
            submitted_slots = list(rendered.timeslots)
        else:
            try:
                submitted_slots = _merge_slot_metadata(
                    validate_timeslots_json(raw_timeslots),
                    course_record.timeslots,
                    school=course_record.school or "ntnu",
                )
            except TimeslotValidationError as exc:
                return self._form_error(
                    request, f"上課時間格式不正確：{exc}", **kwargs,
                )
            # Same rule, for the browsers that post the field anyway (the
            # input is only disabled by JavaScript). Slots identical to
            # the ones rendered say nothing new, so the catalog row keeps
            # its own — copying the term's meetings into it would file
            # this term's hours as the course's permanent schedule.
            timeslots = (
                course_record.timeslots
                if slot_keys(submitted_slots) == rendered.slot_keys()
                else submitted_slots
            )

        # Everything else goes through the ModelForm so max_length,
        # choices, EmailField and the smallint bounds are enforced
        # before the write instead of surfacing as a Postgres 500.
        payload = _course_form_payload(request.POST, {
            "name": course_record.name,
            "english_name": "",
            "credits": str(course_record.credits),
            "category": course_record.category,
            # "absent" means "keep what the page was showing", the same
            # convention the hidden timeslots input relies on — so the
            # default is the rendered room, not the catalog's.
            "classroom": rendered.classroom,
            # Stored values, not "0": an absent key means "keep what is
            # stored" everywhere else in this payload, and defaulting the
            # three capacity inputs to zero silently emptied a course's
            # 修課上限 / 保留名額 / 外系開放 on any POST that did not carry
            # them — which the enrollment gate then reads as unlimited.
            "capacity": str(course_record.capacity),
            "reserved_capacity": str(course_record.reserved_capacity),
            "external_capacity": str(course_record.external_capacity),
            "add_rule": course_record.add_rule,
            "contact_email": "",
            "office": "",
            "office_hours": "",
            "applicable_weeks": "1-18",
            "description": "",
        })
        form = CourseEditForm(payload)
        if not form.is_valid():
            logger.warning(
                "Rejected course edit for %s by teacher %s: invalid %s",
                course_record.code, self.teacher.pk, sorted(form.errors),
            )
            return self._form_error(
                request, _VALIDATION_ERROR_MESSAGE, form=form, **kwargs,
            )

        new_values = dict(form.cleaned_data)
        new_values["timeslots"] = timeslots
        # The room the teacher submitted, which drives the override for
        # this term whether or not the catalog row moves.
        submitted_classroom = new_values["classroom"]
        if submitted_classroom == rendered.classroom:
            # Handed back exactly as rendered: not an edit. Writing it
            # would stamp the term's room onto a catalog row that still
            # holds another term's meeting times, and would make every
            # untouched save look like a change to the students.
            new_values["classroom"] = course_record.classroom
        changed = any(
            getattr(course_record, field) != value
            for field, value in new_values.items()
        )
        for field, value in new_values.items():
            setattr(course_record, field, value)

        # The catalog row and the term override are one edit: a crash
        # between them would leave students looking at a schedule the
        # teacher never approved.
        with transaction.atomic():
            course_record.save(update_fields=list(new_values))
            # The catalog row is only the fallback source of a course's
            # schedule; when this term's offering carries the meeting
            # times, saving the row alone would leave the teacher's
            # change invisible to every student. The override below is
            # what makes the edit win for THIS term, and it is the one
            # place ``import_term_offerings`` cannot overwrite.
            override = sync_teacher_override(
                course_record,
                timeslots=submitted_slots,
                classroom=submitted_classroom,
            )
        if override != "unchanged":
            logger.info(
                "Course %s schedule override for %s: %s (teacher %s)",
                course_record.code, _CURRENT_SEMESTER, override, self.teacher.pk,
            )

        # UC-18 main flow step 3 — only notify when something actually
        # changed; a no-op save must not spam enrolled students.
        if changed:
            _notify_course_updated(course_record)

        return HttpResponseRedirect(f"{request.path}?saved=1")


class SyllabusView(TeacherOnlyMixin, MobileAwareView):  # UC-19
    template_name = "teacher/syllabus.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        course_record = _get_owned_course_or_404(
            self.teacher, self.kwargs["course_code"],
        )

        context["course"] = course_record
        context["course_code"] = course_record.code
        context["semester_label"] = _CURRENT_SEMESTER
        # Real recipient count — the template used to hardcode
        # "95 名學生" / "95 收件人" regardless of actual enrolment. Scoped
        # to ``_CURRENT_SEMESTER`` because a syllabus announcement is
        # delivered to the students taking the course this term, not to
        # everyone who ever took it.
        context["enrolled_count"] = StudentCourseEnrollmentRecord.objects.filter(
            course=course_record,
            semester=_CURRENT_SEMESTER,
            status__in=[
                StudentCourseEnrollmentRecord.Status.PLANNED,
                StudentCourseEnrollmentRecord.Status.ENROLLED,
            ],
        ).count()
        announcements = SyllabusAnnouncementRecord.objects.filter(
            course=course_record,
        ).order_by("-created_at")

        context["announcements"] = [
            {
                "record": announcement,
                "preview_html": render_syllabus_preview(announcement.content),
            }
            for announcement in announcements
        ]
        # Pre-fill the contenteditable editor with the latest published
        # announcement (if any) so teachers can iterate on the wording
        # without retyping everything. Falls back to an empty string —
        # the editor previously hardcoded a fake "林軒田 老師" notice
        # which leaked through to the real UI.
        latest = announcements.first()
        context["announcement_draft"] = latest.content if latest else ""
        # Defaults for the metadata controls; a rejected POST replaces
        # them with what the teacher actually submitted.
        context["form_values"] = {
            "change_type": "grading",
            "notify_target": "enrolled",
        }
        context["selected_channels"] = ["app"]
        context["form_field_errors"] = {}
        return context

    def _form_error(self, request, message: str, *, form=None, **kwargs):
        """Re-render the editor with the teacher's draft and an error.

        The old handler either redirected as if the announcement had been
        published or (on Postgres) 500ed — both threw away the text the
        teacher had just written.
        """
        context = self.get_context_data(**kwargs)
        context["form_values"] = request.POST
        context["selected_channels"] = request.POST.getlist("channels")
        context["announcement_draft"] = request.POST.get("content", "")
        context["form_error"] = message
        field_errors, summary = (
            _flatten_form_errors(form) if form is not None else ({}, [])
        )
        context["form_field_errors"] = field_errors
        context["form_error_items"] = summary
        return self.render_to_response(context)

    def post(self, request, *args, **kwargs):
        course_record = _get_owned_course_or_404(
            self.teacher, self.kwargs["course_code"],
        )

        from apps.teacher.services import DjangoAnnouncementObserver

        # Every posted field goes through the form: ``change_type`` and
        # ``notify_target`` are ``CharField(max_length=32)`` columns that
        # used to take ``request.POST`` verbatim, so an over-length value
        # was silently stored on SQLite and a ``DataError`` 500 on
        # production Postgres, and a crafted ``notify_target`` changed the
        # audience stamped on the row.
        form = SyllabusAnnouncementForm(request.POST)
        if not form.is_valid():
            logger.warning(
                "Rejected syllabus announcement for %s by teacher %s: invalid %s",
                course_record.code, self.teacher.pk, sorted(form.errors),
            )
            return self._form_error(
                request, _ANNOUNCEMENT_ERROR_MESSAGE, form=form, **kwargs,
            )

        # Subject + Observer wiring — the announcement row is persisted
        # by the Observer's update() rather than a direct ORM create
        # here, so the pattern has a real production listener and the
        # downstream notifications view sees the same row as the
        # publisher emitted.
        syllabus_update = SyllabusUpdate()
        syllabus_update.attach(
            DjangoAnnouncementObserver(
                notify_target=form.cleaned_data["notify_target"],
            ),
        )
        syllabus_update.publish(
            course=course_record,
            changes={
                "change_type": form.cleaned_data["change_type"],
                "content": form.cleaned_data["content"],
                "channels": form.cleaned_data["channels"],
            },
        )

        # ``?published=1`` drives the green success banner on the
        # re-rendered page so the teacher gets explicit feedback.
        return HttpResponseRedirect(f"{request.path}?published=1")


class DeptCatalogView(TeacherOnlyMixin, MobileAwareView):  # supporting
    """系所開課目錄 — list all CourseRecord rows for the teacher's
    department, grouped by category.

    Replaces the hardcoded "資工系 38 門 117 學分 必修 8/8" mock.
    """
    template_name = "teacher/dept_catalog.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        department = self.teacher.department or ""

        records = (
            CourseRecord.objects
            .select_related("teacher")
            .filter(teacher__department=department)
            .annotate(
                live_enrolled=Count("enrollments", filter=_LIVE_ENROLLMENT_FILTER),
            )
            .order_by("category", "code")[:200]
        )

        by_category: dict[str, list[dict]] = {}
        total_credits = 0
        for record in records:
            label = {"required": "必修", "elective": "選修", "ge": "通識"}.get(
                record.category, record.category or "其他",
            )
            entry = by_category.setdefault(label, [])
            entry.append({
                "code": record.code,
                "name": record.name,
                "teacher": record.teacher.name if record.teacher else "—",
                "credits": record.credits,
                "enrolled": record.live_enrolled,
                "capacity": record.capacity,
            })
            total_credits += record.credits

        context["department"] = department
        context["category_groups"] = [
            {"label": label, "rows": rows}
            for label, rows in by_category.items()
        ]
        context["total_courses"] = sum(len(g) for g in by_category.values())
        context["total_credits"] = total_credits
        return context


def render_syllabus_preview(markdown: str) -> str:
    """Render a small safe subset of syllabus markdown for announcement cards."""
    escaped = html.escape(markdown)

    escaped = re.sub(r"&lt;del&gt;(.*?)&lt;/del&gt;", r"<del>\1</del>", escaped)
    escaped = re.sub(r"&lt;ins&gt;(.*?)&lt;/ins&gt;", r"<ins>\1</ins>", escaped)
    escaped = re.sub(r"\*\*(.*?)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"`(.*?)`", r"<code>\1</code>", escaped)

    lines = []
    for line in escaped.splitlines():
        line = line.strip()

        if not line:
            continue

        if line.startswith("# "):
            lines.append(f"<strong>{line[2:]}</strong>")
        elif line.startswith("## "):
            lines.append(f"<strong>{line[3:]}</strong>")
        elif line.startswith("- "):
            lines.append(f"• {line[2:]}")
        elif line.startswith("&gt; "):
            lines.append(line[5:])
        else:
            lines.append(line)

    preview = " ".join(lines)
    return preview[:160]


class CourseListView(TeacherOnlyMixin, MobileAwareView):  # UC-18
    """Lists the courses the logged-in teacher owns.

    Renders ``teacher/courses.html`` — the teacher's own
    ``CourseRecord`` rows grouped by category, each with edit /
    syllabus-announcement actions plus a create-course entry point.
    """
    template_name = "teacher/courses.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        teacher_record = self.teacher

        owned_courses = (
            CourseRecord.objects
            .filter(teacher=teacher_record)
            .annotate(
                live_enrolled=Count("enrollments", filter=_LIVE_ENROLLMENT_FILTER),
            )
            .order_by("category", "code")
        )

        by_category: dict[str, list[dict]] = {}
        total_credits = 0
        for record in owned_courses:
            label = _category_zh(record.category)
            entry = by_category.setdefault(label, [])
            entry.append({
                "code": record.code,
                "name": record.name,
                "teacher": record.teacher.name if record.teacher else "—",
                "credits": record.credits,
                "enrolled": record.live_enrolled,
                "capacity": record.capacity,
            })
            total_credits += record.credits

        context["department"] = teacher_record.department or ""
        context["category_groups"] = [
            {"label": label, "rows": rows}
            for label, rows in by_category.items()
        ]
        context["total_courses"] = sum(len(g) for g in by_category.values())
        context["total_credits"] = total_credits
        context["teacher_record"] = teacher_record
        return context


class CreateCourseView(TeacherOnlyMixin, MobileAwareView):  # UC-18
    template_name = "teacher/edit.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["course"] = None
        context["course_code"] = ""
        context["is_create"] = True
        context["semester_label"] = _CURRENT_SEMESTER
        context["form_values"] = _course_form_values(None)
        context["timeslots_json"] = "[]"
        return context

    def _form_error(self, request, message: str, *, form=None, **kwargs):
        """Re-render the create form with an error and the input intact.

        The old behaviour either redirected to an empty form (wiping
        everything the teacher typed) or returned a bare-text 400/403
        page; both threw the input away.
        """
        context = self.get_context_data(**kwargs)
        context["form_values"] = request.POST
        context["form_error"] = message
        field_errors, summary = (
            _flatten_form_errors(form) if form is not None else ({}, [])
        )
        context["form_field_errors"] = field_errors
        context["form_error_items"] = summary
        context["timeslots_json"] = request.POST.get("timeslots", "[]")
        return self.render_to_response(context)

    def post(self, request, *args, **kwargs):
        # Same strict timeslots validation as EditCourseView — reject
        # the whole create rather than silently dropping a malformed
        # payload.
        try:
            timeslots = validate_timeslots_json(
                request.POST.get("timeslots", "[]"),
            )
        except TimeslotValidationError as exc:
            return self._form_error(
                request, f"上課時間格式不正確：{exc}", **kwargs,
            )

        payload = _course_form_payload(request.POST, {
            "code": "",
            "name": "",
            "english_name": "",
            "credits": "3",
            "category": "elective",
            "classroom": "",
            "capacity": "0",
            "reserved_capacity": "0",
            "external_capacity": "0",
            "add_rule": "",
            "contact_email": "",
            "office": "",
            "office_hours": "",
            "applicable_weeks": "1-18",
            "description": "",
        })
        form = CourseCreateForm(payload)
        if not form.is_valid():
            logger.warning(
                "Rejected course create by teacher %s: invalid %s",
                self.teacher.pk, sorted(form.errors),
            )
            return self._form_error(
                request, _VALIDATION_ERROR_MESSAGE, form=form, **kwargs,
            )

        # Newly-created courses belong to the teacher who created them.
        teacher_record = self.teacher
        values = dict(form.cleaned_data)
        code = values.pop("code")
        # Uniqueness is ``(school, code)`` (CourseRecord.Meta), so the
        # same code under another school is a different course and must
        # not collide here.
        school = teacher_record.school or "ntnu"

        # P3 fix — ``update_or_create`` let the create form overwrite an
        # existing catalog row. Guarding only "owned by someone else"
        # left scraped rows with ``teacher IS NULL`` (import_data writes
        # those whenever the catalog lists no instructor) wide open: any
        # logged-in teacher could reassign one to themselves, and the
        # corrupted row then fed student search, planner conflicts and
        # graduation credit math. The create form now never writes over
        # an existing row at all; reassigning an instructor-less course
        # is a 系辦 operation, not a self-service one.
        # ``iexact`` on the code: an exact match let a case variant walk
        # straight past this guard (post ``ge1001`` while ``GE1001``
        # exists and the unique constraint does not fire either), so a
        # teacher could plant a near-duplicate of a real catalog course
        # that students then see twice in search.
        existing = (
            CourseRecord.objects
            .filter(school=school, code__iexact=code)
            .first()
        )
        if existing is not None:
            logger.warning(
                "Blocked create-form overwrite of %s/%s by teacher %s "
                "(current owner %s)",
                school, code, teacher_record.pk, existing.teacher_id,
            )
            if existing.teacher_id == teacher_record.id:
                message = "此課程代碼已是你開設的課程，請至課程列表進入編輯頁修改。"
            elif existing.teacher_id is None:
                message = (
                    "此課程代碼已存在於課程目錄中且尚未指定授課教師，"
                    "無法由此建立；請聯絡系辦將課程指派給你。"
                )
            else:
                message = "此課程代碼已由其他教師使用，無法覆寫。"
            return self._form_error(request, message, **kwargs)

        try:
            CourseRecord.objects.create(
                code=code,
                school=school,
                teacher=teacher_record,
                timeslots=timeslots,
                **values,
            )
        except IntegrityError:
            # Lost the race against a concurrent create with the same
            # (school, code) — report it rather than 500.
            logger.warning(
                "Course create for %s/%s by teacher %s hit a unique conflict",
                school, code, teacher_record.pk,
            )
            return self._form_error(
                request, "此課程代碼剛剛已被建立，請重新整理後確認。", **kwargs,
            )

        return HttpResponseRedirect(f"/teacher/courses/{code}/edit/?saved=1")
