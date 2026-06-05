"""Django Admin for reviews — the spec's 心得審核 (review moderation)
and 歷史成績數據匯入 (historical grade-distribution import) admin tasks
are operated from here.
"""
from django.contrib import admin

from apps.reviews.models import GradeDistributionRecord, ReviewRecord


@admin.register(ReviewRecord)
class ReviewRecordAdmin(admin.ModelAdmin):
    """心得審核 — administrators moderate student reviews here.

    Surfacing the body + author lets an admin review and remove abusive
    content (NFR-5 content moderation).
    """
    list_display = (
        "course", "semester", "rating", "author", "is_anonymous",
        "helpful", "created_label",
    )
    list_filter = ("semester", "rating", "is_anonymous")
    search_fields = ("course__code", "course__name", "body", "author__student_id")
    raw_id_fields = ("course", "author")
    readonly_fields = ("helpful",)


@admin.register(GradeDistributionRecord)
class GradeDistributionRecordAdmin(admin.ModelAdmin):
    """歷史成績分布 — administrators import / maintain the per-course
    grade-distribution rows that drive UC-12's charts."""
    list_display = (
        "course", "year", "a_plus_rate", "a_rate", "b_rate", "c_or_lower_rate",
    )
    list_filter = ("year",)
    search_fields = ("course__code", "course__name")
    raw_id_fields = ("course",)
