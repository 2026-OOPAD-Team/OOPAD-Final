"""Django Admin for graduation — the spec's 畢業規則維護 (graduation rule
maintenance) admin task. Administrators edit requirement sets, their
credit rules, and the courses each rule accepts from here.
"""
from django.contrib import admin

from apps.graduation.models import (
    CourseOfferingRecord,
    GraduationRequirementRecord,
    RequirementCourseRecord,
    RequirementRuleRecord,
    StudentCreditBucketRecord,
    StudentIdentityRecord,
)


class RequirementRuleInline(admin.TabularInline):
    model = RequirementRuleRecord
    extra = 0


@admin.register(GraduationRequirementRecord)
class GraduationRequirementRecordAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "identity_type", "academic_year", "total_required_credits")
    list_filter = ("identity_type", "academic_year")
    search_fields = ("code", "name")
    inlines = (RequirementRuleInline,)


@admin.register(RequirementRuleRecord)
class RequirementRuleRecordAdmin(admin.ModelAdmin):
    list_display = ("requirement", "name", "code_prefix", "min_credits", "max_credits")
    list_filter = ("requirement",)
    search_fields = ("name", "code_prefix")
    raw_id_fields = ("requirement",)


@admin.register(RequirementCourseRecord)
class RequirementCourseRecordAdmin(admin.ModelAdmin):
    list_display = ("rule", "course", "is_required")
    list_filter = ("is_required",)
    raw_id_fields = ("rule", "course")


@admin.register(StudentIdentityRecord)
class StudentIdentityRecordAdmin(admin.ModelAdmin):
    list_display = ("student", "requirement")
    search_fields = ("student__student_id", "student__name", "requirement__code")
    raw_id_fields = ("student", "requirement")


@admin.register(CourseOfferingRecord)
class CourseOfferingRecordAdmin(admin.ModelAdmin):
    list_display = ("course", "semester")
    list_filter = ("semester",)
    raw_id_fields = ("course",)


@admin.register(StudentCreditBucketRecord)
class StudentCreditBucketRecordAdmin(admin.ModelAdmin):
    list_display = ("student", "code_prefix", "earned_credits")
    search_fields = ("student__student_id", "code_prefix")
    raw_id_fields = ("student",)
