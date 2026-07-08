"""Django Admin for reviews — the spec's 心得審核 (review moderation)
and 歷史成績數據匯入 (historical grade-distribution import) admin tasks
are operated from here.
"""
from django.contrib import admin
from django.db.models import Count

from apps.reviews.models import GradeDistributionRecord, ReviewRecord, ReviewReport


@admin.register(ReviewRecord)
class ReviewRecordAdmin(admin.ModelAdmin):
    """心得審核 — administrators moderate student reviews here.

    Surfacing the body + author lets an admin review and remove abusive
    content (NFR-5 content moderation). B3: ``is_hidden`` plus the
    hide/restore actions let an admin take a reported review down (or
    put it back) after審核; taking down is always a manual decision,
    never an automatic threshold.
    """
    list_display = (
        "course", "semester", "rating", "author", "is_anonymous",
        "helpful", "is_hidden", "report_count", "created_label",
    )
    list_filter = ("is_hidden", "semester", "rating", "is_anonymous")
    search_fields = ("course__code", "course__name", "body", "author__student_id")
    raw_id_fields = ("course", "author")
    readonly_fields = ("helpful",)
    actions = ("hide_reviews", "unhide_reviews")

    def get_queryset(self, request):
        # Annotate the report tally so admins can triage by how many
        # students flagged each review.
        return super().get_queryset(request).annotate(
            _report_count=Count("reports"),
        )

    @admin.display(description="檢舉數", ordering="_report_count")
    def report_count(self, obj) -> int:
        return getattr(obj, "_report_count", 0)

    @admin.action(description="隱藏所選評價")
    def hide_reviews(self, request, queryset) -> None:
        updated = queryset.update(is_hidden=True)
        self.message_user(request, f"已隱藏 {updated} 則評價。")

    @admin.action(description="恢復所選評價")
    def unhide_reviews(self, request, queryset) -> None:
        updated = queryset.update(is_hidden=False)
        self.message_user(request, f"已恢復 {updated} 則評價。")


@admin.register(ReviewReport)
class ReviewReportAdmin(admin.ModelAdmin):
    """檢舉紀錄 — the queue an admin審核 before hiding a review.

    Each row shows the reported review's content and reporter so the
    admin can judge without leaving the list; ``review`` links back to
    the ReviewRecord change page where the hide/restore actions live.
    """
    list_display = (
        "review", "review_body_preview", "reporter", "reason", "created_at",
    )
    list_filter = ("created_at",)
    search_fields = (
        "review__course__code", "review__course__name",
        "review__body", "reporter__student_id", "reason",
    )
    raw_id_fields = ("review", "reporter")
    readonly_fields = ("created_at",)

    @admin.display(description="評價內容")
    def review_body_preview(self, obj) -> str:
        body = (obj.review.body or "").strip()
        return (body[:40] + "…") if len(body) > 40 else body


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
