from django.db import models

# Create your models here.
from apps.core.models import CourseRecord, StudentRecord


class ReviewRecord(models.Model):
    course = models.ForeignKey(CourseRecord, on_delete=models.CASCADE)
    # ``author`` links the review back to whoever wrote it. The field is
    # nullable so the seed fixture and any historical reviews without a
    # known author keep loading; the view-layer enforces a non-anonymous
    # author for fresh writes (see WriteReviewView.post). When
    # ``is_anonymous=True`` the UI hides the author name but the FK is
    # still recorded so we can audit votes / spam.
    author = models.ForeignKey(
        StudentRecord,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviews_written",
    )
    semester = models.CharField(max_length=16)
    rating = models.PositiveSmallIntegerField()
    body = models.TextField()
    helpful = models.PositiveIntegerField(default=0)
    is_anonymous = models.BooleanField(default=True)
    created_label = models.CharField(max_length=32, blank=True)
    teaching_quality = models.PositiveSmallIntegerField(default=0)
    content_depth = models.PositiveSmallIntegerField(default=0)
    workload = models.PositiveSmallIntegerField(default=0)
    grading_sweetness = models.PositiveSmallIntegerField(default=0)
    # UC-13: six labelled prose sections (content / teaching / material /
    # homework / grade / verdict). Empty dict for plain UC-11 numeric reviews.
    sections = models.JSONField(default=dict, blank=True)
    # B3 content governance: an admin sets this True to take a review down.
    # Hidden reviews are excluded from every user-facing surface (feed,
    # course detail, home snapshot) and from every rating / A+ aggregate.
    # The row is kept (not deleted) so a moderation decision is reversible.
    is_hidden = models.BooleanField(default=False)

    def __str__(self) -> str:
        return f"{self.course.code} {self.rating}/5"


class ReviewReport(models.Model):
    """B3 abuse report — a student flags a review for admin moderation.

    One row per (review, reporter): the unique constraint makes repeat
    reports idempotent so a student clicking 檢舉 twice never errors and
    never inflates the count. Reports are advisory only; taking a review
    down is a manual admin decision (ReviewRecord.is_hidden), never an
    automatic threshold.
    """

    review = models.ForeignKey(
        ReviewRecord,
        on_delete=models.CASCADE,
        related_name="reports",
    )
    reporter = models.ForeignKey(
        StudentRecord,
        on_delete=models.CASCADE,
        related_name="review_reports",
    )
    reason = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["review", "reporter"],
                name="uniq_review_reporter",
            ),
        ]

    def __str__(self) -> str:
        return f"report#{self.pk} on review#{self.review_id}"

class GradeDistributionRecord(models.Model):
    course = models.ForeignKey(
        CourseRecord,
        on_delete=models.CASCADE,
        related_name="grade_distributions",
    )
    year = models.CharField(max_length=16)
    a_plus_rate = models.FloatField()
    a_rate = models.FloatField()
    b_rate = models.FloatField()
    c_or_lower_rate = models.FloatField()

    def __str__(self) -> str:
        return f"{self.course.code} {self.year}"
