"""Group H views.

Owner: 周星瑀
"""
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404

from apps.core.models import CourseRecord
from apps.core.views import MobileAwareView
from domain.teacher.teacher_portal import CourseInfo, TeacherPortal
from domain.teacher.syllabus_update import SyllabusUpdate
from apps.core.models import CourseRecord, SyllabusAnnouncementRecord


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
        course_record.save(update_fields=["classroom", "capacity", "add_rule"])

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

        context["announcements"] = SyllabusAnnouncementRecord.objects.filter(
            course=course_record,
        ).order_by("-created_at")
        return context

    def post(self, request, *args, **kwargs):
        course_record = get_object_or_404(
            CourseRecord,
            code=self.kwargs["course_code"],
        )

        change_type = request.POST.get("change_type", "")
        content = request.POST.get("content", "").strip()

        syllabus_update = SyllabusUpdate()
        syllabus_update.publish(
            course=course_record,
            changes={
                "change_type": change_type,
                "content": content,
            },
        )

        SyllabusAnnouncementRecord.objects.create(
            course=course_record,
            change_type=change_type,
            content=content,
        )

        return HttpResponseRedirect(request.path)


class DeptCatalogView(MobileAwareView):  # supporting
    template_name = "teacher/dept_catalog.html"

