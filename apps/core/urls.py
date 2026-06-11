"""Site-wide URLs (auth, onboarding, notifications) — apps.core namespace."""
from django.urls import path

from apps.core import views

app_name = "core"

urlpatterns = [
    path("login/", views.LoginView.as_view(), name="login"),
    path("logout/", views.LogoutView.as_view(), name="logout"),
    path("onboarding/", views.OnboardingView.as_view(), name="onboarding"),
    path("notifications/", views.NotificationsView.as_view(), name="notifications"),
    path("me/", views.MeView.as_view(), name="me"),
]
