"""Behavior tests for EmailTemplateGenerator (UC-15)."""
import urllib.parse

import pytest

from domain.core.student import Student
from domain.core.teacher import Teacher
from domain.tools.email_template import EmailTemplateGenerator


@pytest.fixture
def sample_teacher():
    return Teacher(
        name="張文宏",
        email="whchang@ntnu.edu.tw",
        department="CSIE",
        title="教授"
    )

@pytest.fixture
def sample_student():
    return Student(
        student_id="41143204s",
        name="張呈義",
        department="CSIE",
        grade=2
    )

def test_generate_basic_mailto(sample_teacher):
    class MockCourse:
        code = "CSIE2110"
        name = "資料結構"
        teacher = sample_teacher

    generator = EmailTemplateGenerator()
    url = generator.generate(MockCourse)

    assert url.startswith(f"mailto:{sample_teacher.email}?")
    params = urllib.parse.parse_qs(url.split("?")[1])

    assert "[加簽申請] CSIE2110 資料結構" in params["subject"][0]
    assert "張文宏 老師您好" in params["body"][0]
    # Update to full-width parentheses
    assert "我是 [您的系所] 的 [您的姓名]（[您的學號]）" in params["body"][0]

def test_generate_personalized_mailto(sample_teacher, sample_student):
    class MockCourse:
        code = "CSIE2110"
        name = "資料結構"
        teacher = sample_teacher

    generator = EmailTemplateGenerator()
    url = generator.generate(MockCourse, sample_student)

    params = urllib.parse.parse_qs(url.split("?")[1])
    # Matches: "我是 CSIE 的 張呈義（41143204s）"
    assert "我是 CSIE 的 張呈義（41143204s）" in params["body"][0]

def test_mailto_encoding(sample_teacher):
    class MockCourse:
        code = "TEST101"
        name = "Testing Space"
        teacher = sample_teacher

    generator = EmailTemplateGenerator()
    url = generator.generate(MockCourse)

    assert "Testing%20Space" in url
    assert "%0A" in url

def test_get_predefined_templates():
    generator = EmailTemplateGenerator()
    templates = generator.get_predefined_templates()

    assert len(templates) == 5
    assert templates[0].name == "標準誠懇型"
    assert "{teacher}" in templates[0].body
