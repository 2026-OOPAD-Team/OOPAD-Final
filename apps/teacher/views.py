"""Group H views.

Owner: 周星瑀
"""
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404

from apps.core.models import CourseRecord, SyllabusAnnouncementRecord
from apps.core.views import MobileAwareView
from domain.teacher.syllabus_update import SyllabusUpdate
from domain.teacher.teacher_portal import CourseInfo, TeacherPortal
import html
import re

class TeacherDashboardView(MobileAwareView):  # UC-20
    template_name = "teacher/dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        class Review:
            def __init__(self, workload, difficulty, clarity, gain, comment, is_anonymous=True):
                self.workload = workload
                self.difficulty = difficulty
                self.clarity = clarity
                self.gain = gain
                self.comment = comment
                self.is_anonymous = is_anonymous

        class GradeDistribution:
            def __init__(self, year, a_plus_rate, a_rate, b_rate, c_or_lower_rate):
                self.year = year
                self.a_plus_rate = a_plus_rate
                self.a_rate = a_rate
                self.b_rate = b_rate
                self.c_or_lower_rate = c_or_lower_rate

        teacher = DummyTeacher()
        portal = TeacherPortal(teacher)

        reviews = [
            Review(4, 3, 5, 4, "作業偏多，但能學到完整開發流程。"),
            Review(3, 4, 4, 5, "專題很有挑戰，但 code review 很有幫助。"),
        ]

        grade_records = [
            GradeDistribution("111-1", 0.15, 0.35, 0.30, 0.20),
            GradeDistribution("112-1", 0.20, 0.40, 0.25, 0.15),
        ]

        context["review_statistics"] = portal.get_course_review_statistics(reviews)
        context["anonymous_comments"] = portal.list_anonymous_review_comments(reviews)
        context["grade_trend"] = portal.get_grade_trend(grade_records)

        return context

class TeacherProfileView(MobileAwareView):  # supporting
    template_name = "teacher/profile.html"


class DummyTeacher:
    def __init__(self) -> None:
        self.courses = []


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
        course_record.add_rule = course.add_rule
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
                "add_rule",
                "contact_email",
                "office",
                "office_hours",
                "name",
                "english_name",
                "credits",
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