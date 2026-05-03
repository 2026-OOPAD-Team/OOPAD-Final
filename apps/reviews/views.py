"""Group E views (placeholder)."""
from apps.core.views import MobileAwareView


class ReviewsFeedView(MobileAwareView):
    template_name = "reviews/feed.html"


class WantedBoardView(MobileAwareView):
    template_name = "reviews/wanted.html"


class WriteReviewView(MobileAwareView):
    template_name = "reviews/write.html"


class CourseDetailView(MobileAwareView):
    template_name = "reviews/course_detail.html"
