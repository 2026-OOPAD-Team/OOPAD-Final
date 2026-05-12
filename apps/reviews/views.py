"""Group E views.

Owner: 黃以謙 + 張呈義 (UC-15 petition email)
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from django.shortcuts import get_object_or_404

from apps.core.models import CourseRecord, StudentRecord
from apps.core.services import course_record_to_domain
from apps.core.views import MobileAwareView
from domain.tools.email_template import EmailTemplateGenerator

if TYPE_CHECKING:
    from django.http import HttpRequest


_DAY_LABELS = {1: "一", 2: "二", 3: "三", 4: "四", 5: "五", 6: "六", 7: "日"}


class ReviewsFeedView(MobileAwareView):
    template_name = "reviews/feed.html"


class WantedBoardView(MobileAwareView):
    template_name = "reviews/wanted.html"


class WriteReviewView(MobileAwareView):
    template_name = "reviews/write.html"


def _resolve_student(request: HttpRequest) -> StudentRecord | None:
    """Pick the StudentRecord that drives the UC-15 prefill.

    Auth users are looked up by ``username == student_id``; otherwise the
    first student in the DB so the petition modal still has a working
    pre-fill in the demo flow.
    """
    if request.user.is_authenticated:
        try:
            return StudentRecord.objects.get(student_id=request.user.username)
        except StudentRecord.DoesNotExist:
            pass
    return StudentRecord.objects.order_by("id").first()


def _timeslots_display(course) -> str:
    if not course.timeslots:
        return ""
    return "、".join(
        f"週{_DAY_LABELS.get(slot.day, slot.day)} 第 {slot.period} 節"
        for slot in course.timeslots
    )


class CourseDetailView(MobileAwareView):
    """P15: course review detail + UC-15 petition email modal.

    Owner: 黃以謙 + 張呈義
    """

    template_name = "reviews/course_detail.html"

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)
        course_record = get_object_or_404(
            CourseRecord.objects.select_related("teacher"),
            code=kwargs["course_code"],
        )
        course = course_record_to_domain(course_record)

        # Live enrollment count (PLANNED + ENROLLED) for the "X / capacity"
        # display on the card.
        from apps.core.models import StudentCourseEnrollmentRecord  # noqa: PLC0415
        enrolled_count = course_record.enrollments.filter(
            status__in=[
                StudentCourseEnrollmentRecord.Status.PLANNED,
                StudentCourseEnrollmentRecord.Status.ENROLLED,
            ],
        ).count()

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
                "teacherEmail": course.teacher.email,
                "teacherName": course.teacher.name,
                "courseName": course.name,
                "courseCode": course.code,
                "studentName": student_dict["name"] or "[您的姓名]",
                "studentId": student_dict["student_id"] or "[您的學號]",
                "studentDept": student_dict["department"] or "[您的系所]",
            },
        }

        context.update({
            "course": course,
            "course_record": course_record,
            "timeslots_display": _timeslots_display(course),
            "enrolled_count": enrolled_count,
            "templates": templates,
            "student": student_dict,
            "max_chars": generator.MAX_CHARS,
            # Rendered in the template via the ``json_script`` filter — that
            # filter HTML-escapes the JSON for safe embedding inside
            # ``<script type="application/json">`` (it handles ``</script>``
            # injection, backslashes, ``<``, ``>``, ``&`` correctly).
            "petition_config": petition_config,
        })
        return context
