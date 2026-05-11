"""Group E views (placeholder)."""
from django.shortcuts import get_object_or_404

from apps.core.models import CourseRecord, StudentRecord
from apps.core.services import course_record_to_domain, student_record_to_domain
from apps.core.views import MobileAwareView
from domain.tools.email_template import EmailTemplateGenerator


class ReviewsFeedView(MobileAwareView):
    template_name = "reviews/feed.html"


class WantedBoardView(MobileAwareView):
    template_name = "reviews/wanted.html"


class WriteReviewView(MobileAwareView):
    template_name = "reviews/write.html"


class CourseDetailView(MobileAwareView):
    """P15: course review detail + UC-15 integrated.

    Owner: 黃以謙 + 張呈義
    """
    template_name = "reviews/course_detail.html"

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)
        code = kwargs.get("course_code")

        # 爬蟲開發中的過渡方案：直接使用與前端一致的 Mock 資料
        MOCK_COURSES = {
            "CSIE4130": {"name": "人工智慧", "teacher": "李教授", "email": "lee@ntnu.edu.tw"},
            "CSIE3110": {"name": "作業系統", "teacher": "林教授", "email": "lin@ntnu.edu.tw"},
            "MATH2030": {"name": "機率論", "teacher": "范老師", "email": "fan@ntnu.edu.tw"},
            "CSIE3220": {"name": "計算機網路", "teacher": "吳教授", "email": "wu@ntnu.edu.tw"},
        }

        mock = MOCK_COURSES.get(
            code,
            {"name": f"課程 {code}", "teacher": "授課教授", "email": "teacher@ntnu.edu.tw"}
        )

        # 封裝成 Domain 樣式物件，確保 Template 不必改動
        course = type('MockCourse', (), {
            'code': code,
            'name': mock["name"],
            'teacher': type('MockTeacher', (), {
                'name': mock["teacher"],
                'full_label': mock["teacher"],
                'email': mock["email"]
            })(),
            'category_label': '專業課程',
            'credits': 3,
            'location': '公館校區',
            'timeslots_display': '時間詳見課表',
            'enrolled_count': 88,
            'capacity': 100,
            'requires_signature': True,
            'get_grade_dist': lambda: {'a_plus_pct': 35}
        })()

        # 預設學生資訊
        student = {
            'name': '測試學生',
            'student_id': '41143204s',
            'department': '資工系'
        }

        generator = EmailTemplateGenerator()
        context.update({
            'course': course,
            'templates': generator.get_predefined_templates(),
            'student': student,
            'max_chars': generator.MAX_CHARS
        })
        return context
