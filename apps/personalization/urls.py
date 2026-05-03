from django.urls import path

from apps.personalization import views

app_name = "personalization"

urlpatterns = [
    path("", views.CalendarSyncView.as_view(), name="calendar"),
    path("themes/", views.ThemeStoreView.as_view(), name="themes"),
]
