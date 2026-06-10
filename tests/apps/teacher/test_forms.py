"""Tests for ``apps.teacher.forms.validate_timeslots_json``.

The validator gates EditCourseView / CreateCourseView writes to
``CourseRecord.timeslots``. Before it existed, any parseable JSON was
silently persisted; these tests pin down what the validator accepts
and what it rejects so future regressions surface immediately rather
than as malformed catalogue rows in production.
"""
from __future__ import annotations

import pytest

from apps.teacher.forms import TimeslotValidationError, validate_timeslots_json


class TestValidateTimeslotsJson:
    def test_empty_string_returns_empty_list(self) -> None:
        assert validate_timeslots_json("") == []

    def test_empty_list_passes(self) -> None:
        assert validate_timeslots_json("[]") == []

    def test_well_formed_entry_passes(self) -> None:
        result = validate_timeslots_json(
            '[{"day": 1, "period_start": "3", "period_end": "4", "room": "S101"}]',
        )
        assert result == [
            {"day": 1, "period": 3, "room": "S101"},
            {"day": 1, "period": 4, "room": "S101"},
        ]

    def test_room_is_optional(self) -> None:
        result = validate_timeslots_json(
            '[{"day": 2, "period_start": "5", "period_end": "6"}]',
        )
        assert result == [
            {"day": 2, "period": 5},
            {"day": 2, "period": 6},
        ]

    def test_period_a_b_letters_pass(self) -> None:
        result = validate_timeslots_json(
            '[{"day": 5, "period_start": "A", "period_end": "B"}]',
        )
        assert result == [{"day": 5, "period": 11}, {"day": 5, "period": 12}]

    def test_domain_shape_passes(self) -> None:
        result = validate_timeslots_json('[{"day": 3, "period": 10}]')
        assert result == [{"day": 3, "period": 10}]

    def test_grid_shape_passes(self) -> None:
        result = validate_timeslots_json('[{"d": 2, "p": ["3", "4", "A"]}]')
        assert result == [
            {"day": 3, "period": 3},
            {"day": 3, "period": 4},
            {"day": 3, "period": 11},
        ]

    def test_rejects_non_json(self) -> None:
        with pytest.raises(TimeslotValidationError):
            validate_timeslots_json("not json")

    def test_rejects_object_at_root(self) -> None:
        with pytest.raises(TimeslotValidationError):
            validate_timeslots_json('{"day": 1}')

    def test_rejects_non_dict_entry(self) -> None:
        with pytest.raises(TimeslotValidationError):
            validate_timeslots_json("[1, 2, 3]")

    def test_rejects_day_out_of_range(self) -> None:
        with pytest.raises(TimeslotValidationError):
            validate_timeslots_json(
                '[{"day": 0, "period_start": "1", "period_end": "1"}]',
            )
        with pytest.raises(TimeslotValidationError):
            validate_timeslots_json(
                '[{"day": 8, "period_start": "1", "period_end": "1"}]',
            )

    def test_rejects_day_wrong_type(self) -> None:
        with pytest.raises(TimeslotValidationError):
            validate_timeslots_json(
                '[{"day": "1", "period_start": "1", "period_end": "1"}]',
            )

    def test_rejects_invalid_period(self) -> None:
        with pytest.raises(TimeslotValidationError):
            validate_timeslots_json(
                '[{"day": 1, "period_start": "Z", "period_end": "1"}]',
            )
        with pytest.raises(TimeslotValidationError):
            validate_timeslots_json(
                '[{"day": 1, "period_start": "1", "period_end": "16"}]',
            )

    def test_rejects_missing_period_end(self) -> None:
        with pytest.raises(TimeslotValidationError):
            validate_timeslots_json(
                '[{"day": 1, "period_start": "1"}]',
            )

    def test_rejects_oversize_room(self) -> None:
        long_room = "R" * 51
        with pytest.raises(TimeslotValidationError):
            validate_timeslots_json(
                f'[{{"day": 1, "period_start": "1", "period_end": "1", "room": "{long_room}"}}]',
            )

    def test_rejects_non_string_room(self) -> None:
        with pytest.raises(TimeslotValidationError):
            validate_timeslots_json(
                '[{"day": 1, "period_start": "1", "period_end": "1", "room": 101}]',
            )
