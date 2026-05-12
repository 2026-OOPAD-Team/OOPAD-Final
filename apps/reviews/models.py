from django.db import models

# Create your models here.
from apps.core.models import CourseRecord


class ReviewRecord(models.Model):
    course = models.ForeignKey(CourseRecord, on_delete=models.CASCADE)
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

    def __str__(self) -> str:
        return f"{self.course.code} {self.rating}/5"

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
