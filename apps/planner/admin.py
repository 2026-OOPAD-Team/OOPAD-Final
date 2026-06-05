"""Django Admin for planner records — administrators can inspect saved
timetable versions and four-year plans for support / debugging."""
from django.contrib import admin

from apps.planner.models import FuturePlanRecord, TimetableVersionRecord


@admin.register(TimetableVersionRecord)
class TimetableVersionRecordAdmin(admin.ModelAdmin):
    list_display = ("student", "version_id", "name", "semester", "is_active", "updated_at")
    list_filter = ("semester", "is_active")
    search_fields = ("student__student_id", "version_id", "name")
    raw_id_fields = ("student",)


@admin.register(FuturePlanRecord)
class FuturePlanRecordAdmin(admin.ModelAdmin):
    list_display = ("student", "updated_at")
    search_fields = ("student__student_id", "student__name")
    raw_id_fields = ("student",)
    readonly_fields = ("updated_at",)
