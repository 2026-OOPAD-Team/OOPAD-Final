"""EmailTemplateGenerator — UC-15 add-class petition email.

Owner: 張呈義
"""
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from domain.core.course import BaseCourse
    from domain.core.student import Student


@dataclass(frozen=True)
class EmailTemplate:
    """A mail template with name, subject and body placeholders."""
    name: str
    subject: str
    body: str


PREDEFINED_TEMPLATES = [
    EmailTemplate(
        "標準誠懇型",
        "[加簽申請] {course_code} {course}",
        "{teacher} 老師您好：\n\n"
        "我是 {dept} 的 {student_name}（{student_id}）。"
        "因對「{course}」課程內容十分有興趣，希望能申請加簽修課。"
        "若老師願意提供加簽機會，我會非常珍惜，也會認真參與課程學習。\n\n"
        "懇請老師考慮，謝謝老師。"
    ),

    EmailTemplate(
        "精簡效率型",
        "加簽申請：{course_code} {course} - {student_id} {student_name}",
        "{teacher} 老師您好：\n\n"
        "我是 {dept} 的 {student_name}（{student_id}），"
        "想申請加簽「{course}」課程。"
        "若尚有名額或可接受加簽，懇請老師協助，謝謝。"
    ),

    EmailTemplate(
        "動機強烈型",
        "[加簽申請] 希望修習 {course} - {student_name}",
        "{teacher} 老師您好：\n\n"
        "我是 {dept} 的 {student_name}（{student_id}）。"
        "我對 {course} 相關領域一直相當有興趣，也希望能透過這門課進一步扎實相關能力。"
        "由於十分期待能修習老師的課程，因此特地來信申請加簽。"
        "若有機會修課，我一定會認真投入學習。\n\n"
        "懇請老師考慮，謝謝老師。"
    ),

    EmailTemplate(
        "外系／跨級型",
        "[外系加簽申請] {dept} {student_name} 申請修習 {course}",
        "{teacher} 老師您好：\n\n"
        "我是 {dept} 的 {student_name}（{student_id}）。"
        "雖然並非本系學生，但我對「{course}」課程內容很有興趣，"
        "也已具備相關基礎，希望能進一步修習這門課程。"
        "因此想向老師申請加簽，懇請老師給予機會。\n\n"
        "謝謝老師撥冗閱讀。"
    ),

    EmailTemplate(
        "畢業需求型",
        "[加簽申請] {course} - {student_name}",
        "{teacher} 老師您好：\n\n"
        "我是 {dept} 的 {student_name}（{student_id}）。"
        "由於課程安排與畢業學分需求，希望能申請加簽「{course}」課程。"
        "這門課對我目前的修課規劃相當重要，因此誠懇希望老師能協助加簽。\n\n"
        "感謝老師的時間與幫忙。"
    ),
]


class EmailTemplateGenerator:
    """Produce ``mailto:`` URLs for add-class petitions with multiple styles.

    Owner: 張呈義
    """

    MAX_CHARS = 500

    def get_predefined_templates(self) -> list[EmailTemplate]:
        """Return the 5 standard petition styles."""
        return PREDEFINED_TEMPLATES

    def apply_variables(
        self, template_body: str, course: 'BaseCourse', student: 'Student' = None
    ) -> str:
        """Replace placeholders with actual data. Ensures length is within limits."""
        data = {
            "{teacher}": course.teacher.name,
            "{course}": course.name,
            "{course_code}": course.code,
            "{student_name}": student.name if student else "[您的姓名]",
            "{student_id}": student.student_id if student else "[您的學號]",
            "{dept}": student.department if student else "[您的系所]",
        }
        content = template_body
        for placeholder, value in data.items():
            content = content.replace(placeholder, value)

        return content[:self.MAX_CHARS]

    def generate(self, course: 'BaseCourse', student: 'Student' = None) -> str:
        """Generate a complete mailto URL using the default template."""
        tpl = self.get_predefined_templates()[0]
        subject = self.apply_variables(tpl.subject, course, student)
        body = self.apply_variables(tpl.body, course, student)

        import urllib.parse
        params = urllib.parse.urlencode(
            {"subject": subject, "body": body},
            quote_via=urllib.parse.quote
        )
        return f"mailto:{course.teacher.email}?{params}"
