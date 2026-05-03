"""Group H views.

Owner: 周星瑀
"""
from apps.core.views import MobileAwareView


class TeacherDashboardView(MobileAwareView):  # UC-20
    template_name = "teacher/dashboard.html"


class TeacherProfileView(MobileAwareView):  # supporting
    template_name = "teacher/profile.html"


class EditCourseView(MobileAwareView):  # UC-18
    template_name = "teacher/edit.html"


class SyllabusView(MobileAwareView):  # UC-19
    template_name = "teacher/syllabus.html"


class DeptCatalogView(MobileAwareView):  # supporting
    template_name = "teacher/dept_catalog.html"
