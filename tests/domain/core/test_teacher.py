"""Tests for Teacher (domain/core/teacher.py)."""
import pytest

from domain.core.teacher import Teacher


def test_teacher_has_required_fields() -> None:
    t = Teacher(name="林軒田", email="lin@ntnu.edu.tw", department="CSIE", title="教授")
    assert t.name == "林軒田"
    assert t.email == "lin@ntnu.edu.tw"


def test_email_must_be_valid_format() -> None:
    with pytest.raises(ValueError):
        Teacher(name="X", email="not-an-email", department="CSIE", title="教授")


def test_full_label_combines_title_and_name() -> None:
    t = Teacher(name="陳怡君", email="chen@ntnu.edu.tw", department="MATH", title="副教授")
    assert t.full_label == "陳怡君 副教授"
