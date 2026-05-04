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