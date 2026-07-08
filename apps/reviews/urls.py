from django.urls import path

from apps.reviews import views

app_name = "reviews"

urlpatterns = [
    path("", views.ReviewsFeedView.as_view(), name="feed"),
    path("wanted/", views.WantedBoardView.as_view(), name="wanted"),
    path("write/", views.WriteReviewView.as_view(), name="write"),
    path(
        "write/<str:course_code>/",
        views.WriteReviewView.as_view(),
        name="write-for-course",
    ),
    path(
        "helpful/<int:review_id>/",
        views.ReviewHelpfulView.as_view(),
        name="helpful",
    ),
    path(
        "report/<int:review_id>/",
        views.ReviewReportView.as_view(),
        name="report",
    ),
    path("<str:course_code>/", views.CourseDetailView.as_view(), name="detail"),
]
