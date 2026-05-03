"""Top-level URL routing."""
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("apps.core.urls")),  # site-wide auth/onboarding/notifications
    path("", include("apps.courses.urls")),
    path("planner/", include("apps.planner.urls")),
    path("graduation/", include("apps.graduation.urls")),
    path("reviews/", include("apps.reviews.urls")),
    path("calendar-sync/", include("apps.personalization.urls")),
    path("teacher/", include("apps.teacher.urls")),
]
