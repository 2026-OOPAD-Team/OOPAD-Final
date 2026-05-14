"""Group E views (placeholder)."""
import json

from django.shortcuts import get_object_or_404

from apps.core.models import CourseRecord
from apps.core.views import MobileAwareView
from apps.reviews.models import GradeDistributionRecord
from domain.reviews.grade_distribution import GradeDistribution


class ReviewsFeedView(MobileAwareView):
    template_name = "reviews/feed.html"


class WantedBoardView(MobileAwareView):
    template_name = "reviews/wanted.html"


class WriteReviewView(MobileAwareView):
    template_name = "reviews/write.html"


class CourseDetailView(MobileAwareView):
    template_name = "reviews/course_detail.html"
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        course_code=self.kwargs["course_code"]
        obj = get_object_or_404(CourseRecord, code=course_code)
        # fetch all GradeDistributionRecord rows for this course, sorted newest year first
        # .filter(course=obj) → WHERE course_id = obj.pk
        # .order_by("-year")  → ORDER BY year DESC (- prefix = descending)
        records = GradeDistributionRecord.objects.filter(course=obj).order_by("-year")
        distributions=[]
        for r in records:
            distributions.append(GradeDistribution(year=r.year,
                                                a_plus_rate=r.a_plus_rate,
                                                a_rate=r.a_rate,
                                                b_rate=r.b_rate,
                                                c_or_lower_rate=r.c_or_lower_rate )
                                                )
        dist_json={d.year: d.to_chart_dict() for d in distributions}
        ctx["course"] = obj
        ctx["distributions"] = distributions
        ctx["dist_json"] = json.dumps(dist_json)
        return ctx



