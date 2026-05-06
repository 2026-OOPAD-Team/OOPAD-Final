"""Contract tests for StudentRecord ORM model.

Ensure all groups can rely on StudentRecord having stable fields,
especially enrolled_course_ids which UC-1 Search needs.
"""

from apps.core.models import StudentRecord


class TestStudentRecordContract:
    """驗證 StudentRecord 有所有必需欄位"""

    def test_has_enrolled_course_ids_field(self):
        """StudentRecord 必須有 enrolled_course_ids JSONField"""
        assert hasattr(StudentRecord, "enrolled_course_ids"), (
            "StudentRecord 缺少 enrolled_course_ids 欄位。"
            "UC-1 Search 需要此欄位追蹤學生已修課程。"
        )

    def test_enrolled_course_ids_is_json_field(self):
        """enrolled_course_ids 必須是 JSONField"""
        field = StudentRecord._meta.get_field("enrolled_course_ids")
        assert field.get_internal_type() == "JSONField", (
            f"enrolled_course_ids 應為 JSONField，但是 {field.get_internal_type()}"
        )

    def test_enrolled_course_ids_defaults_to_empty_list(self):
        """enrolled_course_ids 預設值應為空 list"""
        field = StudentRecord._meta.get_field("enrolled_course_ids")
        # JSONField default 是 callable 或 value
        default = field.default
        default_value = default() if callable(default) else default
        assert default_value == [], (
            f"enrolled_course_ids 預設值應為 []，但是 {default_value}"
        )

    def test_enrolled_course_ids_allows_blank(self):
        """enrolled_course_ids 允許 blank=True（不必填）"""
        field = StudentRecord._meta.get_field("enrolled_course_ids")
        assert field.blank is True, "enrolled_course_ids 應允許 blank=True"

    def test_existing_fields_unchanged(self):
        """確保既有欄位都還在（backward compatibility）"""
        existing_fields = {
            "student_id",
            "name",
            "department",
            "grade",
        }
        model_fields = {f.name for f in StudentRecord._meta.get_fields()}
        assert existing_fields.issubset(model_fields), (
            f"StudentRecord 遺失必需欄位。"
            f"預期: {existing_fields}, 現有: {model_fields}"
        )
