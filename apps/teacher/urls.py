from django.urls import path

from apps.teacher import views

app_name = "teacher"

urlpatterns = [
    path("", views.TeacherDashboardView.as_view(), name="dashboard"),
        path("courses/new/", views.CreateCourseView.as_view(), name="create"),
    path("profile/<str:teacher_id>/", views.TeacherProfileView.as_view(), name="profile"),
    path("courses/<str:course_code>/edit/", views.EditCourseView.as_view(), name="edit"),
    path("courses/<str:course_code>/syllabus/", views.SyllabusView.as_view(), name="syllabus"),
    path("dept-catalog/", views.DeptCatalogView.as_view(), name="dept-catalog"),

]
