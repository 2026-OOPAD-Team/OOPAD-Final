"""Group H views.

Owner: 周星瑀
"""
import html
import json
import re
from collections import Counter

from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Count, Q
from django.http import Http404, HttpResponseBadRequest, HttpResponseForbidden, HttpResponseRedirect
from django.shortcuts import get_object_or_404

from apps.core import semester as current_semester
from apps.core.models import (
    CourseRecord,
    StudentCourseEnrollmentRecord,
    SyllabusAnnouncementRecord,
    TeacherRecord,
)
from apps.core.views import MobileAwareView
from apps.reviews.models import GradeDistributionRecord, ReviewRecord
from apps.teacher.forms import TimeslotValidationError, validate_timeslots_json
from domain.teacher.syllabus_update import SyllabusUpdate
from domain.teacher.teacher_portal import TeacherPortal

# Keep a module-local alias so the rest of the file reads naturally;
# centralised in ``apps.core.semester`` so we only update one constant
# at term rollover.
_CURRENT_SEMESTER = current_semester.CODE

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


# ---------------------------------------------------------------------------
# Keyword cloud for UC-20 — extract simple frequent terms from review bodies.
# ---------------------------------------------------------------------------
# 黑名單裡的詞太通用，放在 cloud 沒資訊量；過濾掉避免畫面被 "課程 / 老師 / 學生"
# 之類的高頻雜訊吃掉。
_CLOUD_STOPWORDS: frozenset[str] = frozenset({
    "課程", "老師", "教授", "學生", "本課", "這門", "建議", "覺得",
    "可以", "需要", "比較", "不過", "如果", "因為", "所以",
})
_CLOUD_TOKEN_RE = re.compile(r"[一-鿿]{2,4}")


def _extract_review_keywords(
    reviews: list[ReviewRecord], top_k: int = 10,
) -> list[dict]:
    """Pull the top-k 2-4 char Chinese tokens out of review bodies.

    Returns ``[{"text": ..., "count": ...}, ...]`` ordered by count desc.
    A real implementation would use jieba + TF-IDF, but for the dashboard
    cloud a simple Counter over short bigrams/trigrams gives a decent
    signal without pulling in heavy NLP deps just for this UI block.
    """
    counter: Counter[str] = Counter()
    for review in reviews:
        body = (review.body or "").strip()
        if not body:
            continue
        for token in _CLOUD_TOKEN_RE.findall(body):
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
            .filter(course_id__in=owned_course_ids)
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
        context["overall_rating"] = round(
            (
                review_statistics["teaching_quality"]
                + review_statistics["content_depth"]
                + review_statistics["grading_sweetness"]
            )
            / 3,
            1,
        )
        context["overall_rating_int"] = round(context["overall_rating"])
        context["is_following_teacher"] = False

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
                live_enrolled=Count(
                    "enrollments",
                    filter=Q(enrollments__status__in=[
                        StudentCourseEnrollmentRecord.Status.PLANNED,
                        StudentCourseEnrollmentRecord.Status.ENROLLED,
                    ]),
                ),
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
            .filter(course__in=owned_courses)
            .select_related("course")
            .order_by("-id")
        )
        review_count = len(reviews)

        portal = TeacherPortal()
        review_statistics = portal.get_course_review_statistics(reviews)
        overall_rating = (
            round(
                (
                    review_statistics["teaching_quality"]
                    + review_statistics["content_depth"]
                    + review_statistics["grading_sweetness"]
                ) / 3,
                1,
            ) if review_count else 0.0
        )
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


class EditCourseView(TeacherOnlyMixin, MobileAwareView):  # UC-18
    template_name = "teacher/edit.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        course_record = _get_owned_course_or_404(
            self.teacher, self.kwargs["course_code"],
        )

        context["course"] = course_record
        context["course_code"] = course_record.code
        context["timeslots_json"] = json.dumps(course_record.timeslots)
        return context

    def post(self, request, *args, **kwargs):
        course_record = _get_owned_course_or_404(
            self.teacher, self.kwargs["course_code"],
        )

        try:
            capacity = int(request.POST.get("capacity", "0"))
            reserved_capacity = int(request.POST.get("reserved_capacity", "0"))
            external_capacity = int(request.POST.get("external_capacity", "0"))
            credits = int(request.POST.get("credits", course_record.credits))
        except (ValueError, TypeError):
            # Invalid integer input — fall back to existing values
            capacity = course_record.capacity
            reserved_capacity = course_record.reserved_capacity
            external_capacity = course_record.external_capacity
            credits = course_record.credits

        if capacity < 0:
            capacity = 0
        if credits < 0:
            credits = 0

        # Validate the timeslots blob *before* mutating the row — a bad
        # JSON shape used to be silently swallowed (the row was saved
        # with the previous list), which masked client-side bugs and
        # let malformed dicts leak into ``CourseRecord.timeslots``.
        raw_timeslots = request.POST.get("timeslots")
        if raw_timeslots is None:
            timeslots = course_record.timeslots
        else:
            try:
                timeslots = validate_timeslots_json(raw_timeslots)
            except TimeslotValidationError as exc:
                return HttpResponseBadRequest(str(exc))

        course_record.classroom = request.POST.get("classroom", course_record.classroom)
        course_record.capacity = capacity
        course_record.reserved_capacity = reserved_capacity
        course_record.external_capacity = external_capacity
        course_record.add_rule = request.POST.get("add_rule", course_record.add_rule)
        course_record.timeslots = timeslots
        course_record.applicable_weeks = request.POST.get("applicable_weeks", "1-18")
        course_record.description = request.POST.get("description", "")
        course_record.contact_email = request.POST.get("contact_email", "")
        course_record.office = request.POST.get("office", "")
        course_record.office_hours = request.POST.get("office_hours", "")
        course_record.name = request.POST.get("name", course_record.name)
        course_record.english_name = request.POST.get("english_name", "")
        course_record.credits = credits

        course_record.save(update_fields=[
            "classroom", "capacity", "reserved_capacity", "external_capacity",
            "add_rule", "timeslots", "description", "contact_email", "office",
            "office_hours", "name", "english_name", "credits", "applicable_weeks",
        ])

        return HttpResponseRedirect(request.path)


class SyllabusView(TeacherOnlyMixin, MobileAwareView):  # UC-19
    template_name = "teacher/syllabus.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        course_record = _get_owned_course_or_404(
            self.teacher, self.kwargs["course_code"],
        )

        context["course"] = course_record
        context["course_code"] = course_record.code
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
        return context

    def post(self, request, *args, **kwargs):
        course_record = _get_owned_course_or_404(
            self.teacher, self.kwargs["course_code"],
        )

        from apps.teacher.services import DjangoAnnouncementObserver

        change_type = request.POST.get("change_type", "")
        content = request.POST.get("content", "").strip()
        channels = request.POST.getlist("channels")
        notify_target = request.POST.get("notify_target", "enrolled")

        # Subject + Observer wiring — the announcement row is persisted
        # by the Observer's update() rather than a direct ORM create
        # here, so the pattern has a real production listener and the
        # downstream notifications view sees the same row as the
        # publisher emitted.
        syllabus_update = SyllabusUpdate()
        syllabus_update.attach(
            DjangoAnnouncementObserver(notify_target=notify_target),
        )
        syllabus_update.publish(
            course=course_record,
            changes={
                "change_type": change_type,
                "content": content,
                "channels": channels,
            },
        )

        return HttpResponseRedirect(request.path)


class DeptCatalogView(TeacherOnlyMixin, MobileAwareView):  # supporting
    """系所開課目錄 — list all CourseRecord rows for the teacher's
    department, grouped by category.

    Replaces the hardcoded "資工系 38 門 117 學分 必修 8/8" mock.
    """
    template_name = "teacher/dept_catalog.html"

    def get_context_data(self, **kwargs):
        from django.db.models import Count, Q

        from apps.core.models import StudentCourseEnrollmentRecord

        context = super().get_context_data(**kwargs)
        department = self.teacher.department or ""

        records = (
            CourseRecord.objects
            .select_related("teacher")
            .filter(teacher__department=department)
            .annotate(
                live_enrolled=Count(
                    "enrollments",
                    filter=Q(enrollments__status__in=[
                        StudentCourseEnrollmentRecord.Status.PLANNED,
                        StudentCourseEnrollmentRecord.Status.ENROLLED,
                    ]),
                ),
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

    The prod browser audit hit ``/teacher/courses/`` directly and got a
    404 — the view never existed. This is the minimum the audit
    expected: a paginated list of the teacher's own ``CourseRecord``
    rows with edit / syllabus links. The template falls back to
    ``dept_catalog.html`` (which already renders a similar table) so we
    don't have to ship a brand-new template just to clear the 404.
    """
    template_name = "teacher/courses.html"

    def get_template_names(self) -> list[str]:
        # Prefer the dedicated template if it exists; otherwise reuse
        # the dept-catalog table which is already styled for this kind
        # of grid. Django's loader will pick the first one that
        # resolves so adding ``teacher/courses.html`` later is purely
        # additive.
        names = super().get_template_names()
        return [*names, "teacher/dept_catalog.html"]

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        teacher_record = self.teacher

        owned_courses = (
            CourseRecord.objects
            .filter(teacher=teacher_record)
            .annotate(
                live_enrolled=Count(
                    "enrollments",
                    filter=Q(enrollments__status__in=[
                        StudentCourseEnrollmentRecord.Status.PLANNED,
                        StudentCourseEnrollmentRecord.Status.ENROLLED,
                    ]),
                ),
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
        context["timeslots_json"] = "[]"
        return context

    def post(self, request, *args, **kwargs):
        # Same strict timeslots validation as EditCourseView — reject
        # the whole create rather than silently dropping a malformed
        # payload.
        try:
            timeslots = validate_timeslots_json(
                request.POST.get("timeslots", "[]"),
            )
        except TimeslotValidationError as exc:
            return HttpResponseBadRequest(str(exc))
        code = request.POST.get("code", "").strip()
        name = request.POST.get("name", "").strip()

        if not code or not name:
            return HttpResponseRedirect(request.path)

        # Newly-created courses belong to the teacher who created them.
        teacher_record = self.teacher

        # P0 fix — ``update_or_create`` used to let any logged-in
        # teacher overwrite a row that already belonged to someone
        # else, silently reassigning the ``teacher`` FK. Now we
        # explicitly forbid touching a row owned by a different
        # teacher; only the existing owner (or a brand-new code) is
        # allowed through.
        existing = CourseRecord.objects.filter(code=code).first()
        if (
            existing is not None
            and existing.teacher_id is not None
            and existing.teacher_id != teacher_record.id
        ):
            return HttpResponseForbidden(
                "此課程代碼已由其他教師使用，無法覆寫。",
            )

        classroom = request.POST.get("classroom", "").strip()
        add_rule = request.POST.get("add_rule", "").strip()

        try:
            capacity = int(request.POST.get("capacity", "0"))
            credits = int(request.POST.get("credits", "3"))
            reserved_capacity = int(request.POST.get("reserved_capacity", "0"))
            external_capacity = int(request.POST.get("external_capacity", "0"))
        except (ValueError, TypeError):
            capacity = 0
            credits = 3
            reserved_capacity = 0
            external_capacity = 0

        if capacity < 0:
            capacity = 0
        if credits < 0:
            credits = 3

        CourseRecord.objects.update_or_create(
            code=code,
            defaults={
                "name": name,
                "english_name": request.POST.get("english_name", "").strip(),
                "credits": credits,
                "teacher": teacher_record,
                "category": request.POST.get("category", "elective"),
                "classroom": classroom,
                "capacity": capacity,
                "add_rule": add_rule,
                "contact_email": request.POST.get("contact_email", "").strip(),
                "office": request.POST.get("office", "").strip(),
                "office_hours": request.POST.get("office_hours", "").strip(),
                "reserved_capacity": reserved_capacity,
                "external_capacity": external_capacity,
                "description": request.POST.get("description", ""),
                "timeslots": timeslots,
                "applicable_weeks": request.POST.get("applicable_weeks", "1-18"),
            },
        )

        return HttpResponseRedirect(f"/teacher/courses/{code}/edit/")
