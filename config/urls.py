"""Top-level URL routing."""
from django.contrib import admin
from django.urls import include, path

from apps.core.views import healthz

urlpatterns = [
    path("admin/", admin.site.urls),
    # Lightweight health probe (review F19). Kept top-level and un-namespaced
    # so infra can hit /healthz/ directly; railway.json still probes /login/
    # until an operator switches healthcheckPath over.
    path("healthz/", healthz, name="healthz"),
    path("", include("apps.core.urls")),  # site-wide auth/onboarding/notifications
    path("", include("apps.courses.urls")),
    path("planner/", include("apps.planner.urls")),
    path("graduation/", include("apps.graduation.urls")),
    path("reviews/", include("apps.reviews.urls")),
    path("calendar-sync/", include("apps.personalization.urls")),
    path("teacher/", include("apps.teacher.urls")),
]
