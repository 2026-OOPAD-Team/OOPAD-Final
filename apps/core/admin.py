"""Django Admin registrations for the core records.

The 系統管理員 (administrator) actor in the spec works through Django
Admin: importing historical data, maintaining catalog records, and
moderating content. Registering the models here is what makes that
actor functional — without it the admin site is empty and the fourth
actor has nothing to operate.
"""
from django.contrib import admin

from apps.core.models import (
    CourseOffering,
    CourseOfferingTimeSlot,
    CourseRecord,
    SchoolPeriodSchedule,
    StudentCourseEnrollmentRecord,
    StudentRecord,
    SyllabusAnnouncementRecord,
    TeacherRecord,
)


@admin.register(TeacherRecord)
class TeacherRecordAdmin(admin.ModelAdmin):
    list_display = ("name", "email", "department", "title", "school")
    list_filter = ("school", "department", "title")
    search_fields = ("name", "email", "department")


@admin.register(CourseRecord)
class CourseRecordAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "credits", "category", "teacher", "school", "capacity")
    list_filter = ("school", "category", "credits")
    search_fields = ("code", "name", "english_name")
    autocomplete_fields = ("teacher",)
    list_select_related = ("teacher",)


@admin.register(CourseOffering)
class CourseOfferingAdmin(admin.ModelAdmin):
    list_display = (
        "course_code", "name", "school", "year", "term",
        "department", "credits", "teacher_name", "capacity",
    )
    list_filter = ("school", "year", "term", "category")
    search_fields = ("course_code", "name", "teacher_name", "serial_number")


@admin.register(SchoolPeriodSchedule)
class SchoolPeriodScheduleAdmin(admin.ModelAdmin):
    list_display = ("school", "campus", "period_code", "start_time", "end_time")
    list_filter = ("school", "campus")
    search_fields = ("period_code",)


@admin.register(CourseOfferingTimeSlot)
class CourseOfferingTimeSlotAdmin(admin.ModelAdmin):
    list_display = ("offering", "day", "period_code", "start_time", "end_time")
    list_filter = ("day",)
    raw_id_fields = ("offering",)


@admin.register(StudentRecord)
class StudentRecordAdmin(admin.ModelAdmin):
    list_display = ("student_id", "name", "department", "grade", "school")
    list_filter = ("school", "department", "grade")
    search_fields = ("student_id", "name")


@admin.register(StudentCourseEnrollmentRecord)
class StudentCourseEnrollmentRecordAdmin(admin.ModelAdmin):
    list_display = ("student", "course", "semester", "status", "grade", "credits_earned")
    list_filter = ("status", "semester")
    search_fields = ("student__student_id", "student__name", "course__code")
    raw_id_fields = ("student", "course")


@admin.register(SyllabusAnnouncementRecord)
class SyllabusAnnouncementRecordAdmin(admin.ModelAdmin):
    list_display = ("course", "change_type", "notify_target", "published", "created_at")
    list_filter = ("published", "change_type", "notify_target")
    search_fields = ("course__code", "content")
    raw_id_fields = ("course",)
    list_editable = ("published",)
