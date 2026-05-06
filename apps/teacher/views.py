"""Group H views.

Owner: 周星瑀
"""
import html
import json
import re

from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404

from apps.core.models import CourseRecord, SyllabusAnnouncementRecord
from apps.core.views import MobileAwareView
from apps.reviews.models import GradeDistributionRecord, ReviewRecord
from domain.teacher.syllabus_update import SyllabusUpdate
from domain.teacher.teacher_portal import CourseInfo, TeacherPortal


class DummyTeacher:
    def __init__(self) -> None:
        self.courses = []

class TeacherDashboardView(MobileAwareView):  # UC-20
    template_name = "teacher/dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        teacher = DummyTeacher()
        portal = TeacherPortal(teacher)

        review_records = ReviewRecord.objects.select_related("course").order_by("-id")
        reviews = list(review_records)

        grade_records = list(GradeDistributionRecord.objects.order_by("year"))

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
        context["current_course_count"] = 2
        context["total_credits"] = 6

        return context

class TeacherProfileView(MobileAwareView):  # supporting
    template_name = "teacher/profile.html"


class EditCourseView(MobileAwareView):  # UC-18
    template_name = "teacher/edit.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        course_record = get_object_or_404(
            CourseRecord,
            code=self.kwargs["course_code"],
        )

        context["course"] = course_record
        context["course_code"] = course_record.code
        context["timeslots_json"] = json.dumps(course_record.timeslots)
        return context

    def post(self, request, *args, **kwargs):
        course_record = get_object_or_404(
            CourseRecord,
            code=self.kwargs["course_code"],
        )

        course = CourseInfo(
            code=course_record.code,
            name=course_record.name,
            time_slot="",
            classroom=course_record.classroom,
            capacity=course_record.capacity,
            add_rule=course_record.add_rule,
        )

        teacher = DummyTeacher()
        portal = TeacherPortal(teacher)

        portal.edit_course_info(
            course,
            classroom=request.POST.get("classroom"),
            capacity=int(request.POST.get("capacity", "0")),
            add_rule=request.POST.get("add_rule"),
        )

        course_record.classroom = course.classroom
        course_record.capacity = course.capacity
        course_record.reserved_capacity = int(
            request.POST.get("reserved_capacity", "0")
        )
        course_record.external_capacity = int(
            request.POST.get("external_capacity", "0")
        )
        course_record.add_rule = course.add_rule

        try:
            course_record.timeslots = json.loads(request.POST.get("timeslots", "[]"))
        except json.JSONDecodeError:
            course_record.timeslots = []
        course_record.applicable_weeks = request.POST.get("applicable_weeks", "1-18")
        course_record.description = request.POST.get("description", "")
        course_record.contact_email = request.POST.get("contact_email", "")
        course_record.office = request.POST.get("office", "")
        course_record.office_hours = request.POST.get("office_hours", "")
        course_record.name = request.POST.get("name", course_record.name)
        course_record.english_name = request.POST.get("english_name", "")
        course_record.credits = int(request.POST.get("credits", course_record.credits))

        course_record.save(
            update_fields=[
                "classroom",
                "capacity",
                "reserved_capacity",
                "external_capacity",
                "add_rule",
                "timeslots",
                "description",
                "contact_email",
                "office",
                "office_hours",
                "name",
                "english_name",
                "credits",
                "applicable_weeks",
            ]
        )

        return HttpResponseRedirect(request.path)


class SyllabusView(MobileAwareView):  # UC-19
    template_name = "teacher/syllabus.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        course_record = get_object_or_404(
            CourseRecord,
            code=self.kwargs["course_code"],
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
        return context

    def post(self, request, *args, **kwargs):
        course_record = get_object_or_404(
            CourseRecord,
            code=self.kwargs["course_code"],
        )

        change_type = request.POST.get("change_type", "")
        content = request.POST.get("content", "").strip()
        channels = request.POST.getlist("channels")
        notify_target = request.POST.get("notify_target", "enrolled")
        syllabus_update = SyllabusUpdate()
        syllabus_update.publish(
            course=course_record,
            changes={
                "change_type": change_type,
                "content": content,
                "channels": channels,
            },
        )

        SyllabusAnnouncementRecord.objects.create(
            course=course_record,
            change_type=change_type,
            content=content,
            channels=channels,
            notify_target=notify_target,
        )

        return HttpResponseRedirect(request.path)


class DeptCatalogView(MobileAwareView):  # supporting
    template_name = "teacher/dept_catalog.html"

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

class CreateCourseView(MobileAwareView):  # UC-18
    template_name = "teacher/edit.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["course"] = None
        context["course_code"] = ""
        context["is_create"] = True
        context["timeslots_json"] = "[]"
        return context

    def post(self, request, *args, **kwargs):
        try:
            timeslots = json.loads(request.POST.get("timeslots", "[]"))
        except json.JSONDecodeError:
            timeslots = []
        code = request.POST.get("code", "").strip()
        name = request.POST.get("name", "").strip()

        if not code or not name:
            return HttpResponseRedirect(request.path)

        first_course = CourseRecord.objects.select_related("teacher").first()
        if first_course is None:
            return HttpResponseRedirect(request.path)

        teacher_record = first_course.teacher

        classroom = request.POST.get("classroom", "").strip()
        capacity = int(request.POST.get("capacity", "0"))
        add_rule = request.POST.get("add_rule", "").strip()

        teacher = DummyTeacher()
        portal = TeacherPortal(teacher)
        portal.create_course(
            code=code,
            name=name,
            time_slot="",
            classroom=classroom,
            capacity=capacity,
            add_rule=add_rule,
        )

        CourseRecord.objects.create(
            code=code,
            name=name,
            english_name=request.POST.get("english_name", "").strip(),
            credits=int(request.POST.get("credits", "3")),
            teacher=teacher_record,
            category=request.POST.get("category", "elective"),
            classroom=classroom,
            capacity=capacity,
            add_rule=add_rule,
            contact_email=request.POST.get("contact_email", "").strip(),
            office=request.POST.get("office", "").strip(),
            office_hours=request.POST.get("office_hours", "").strip(),
            reserved_capacity=int(request.POST.get("reserved_capacity", "0")),
            external_capacity=int(request.POST.get("external_capacity", "0")),
            description=request.POST.get("description", ""),
            timeslots=timeslots,
            applicable_weeks=request.POST.get("applicable_weeks", "1-18"),

        )

        return HttpResponseRedirect(f"/teacher/courses/{code}/edit/")

