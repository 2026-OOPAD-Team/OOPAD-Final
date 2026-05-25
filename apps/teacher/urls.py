from django.urls import path

from apps.teacher import views

app_name = "teacher"

# Keep ``/teacher/`` mapped to the dashboard for backwards compatibility,
# but expose the explicit ``/teacher/dashboard/`` path so the prod browser
# audit URLs resolve. ``teacher:dashboard`` now points at the explicit
# form so ``reverse("teacher:dashboard")`` lands on
# ``/teacher/dashboard/`` rather than the bare ``/teacher/`` root.
urlpatterns = [
    path("", views.TeacherDashboardView.as_view(), name="root"),
    path("dashboard/", views.TeacherDashboardView.as_view(), name="dashboard"),
    path("courses/", views.CourseListView.as_view(), name="courses"),
    path("courses/new/", views.CreateCourseView.as_view(), name="create"),
    path("courses/<str:course_code>/edit/", views.EditCourseView.as_view(), name="edit"),
    path(
        "courses/<str:course_code>/syllabus/",
        views.SyllabusView.as_view(),
        name="syllabus-course",
    ),
    # Audit-friendly shortcut: the prod audit hit ``/teacher/syllabus/<code>/``
    # directly so we expose the same view under that path.
    path("syllabus/<str:course_code>/", views.SyllabusView.as_view(), name="syllabus"),
    path("profile/<str:teacher_id>/", views.TeacherProfileView.as_view(), name="profile"),
    path("dept-catalog/", views.DeptCatalogView.as_view(), name="dept-catalog"),
]
