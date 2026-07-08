"""Tests for ``apps.teacher.forms.validate_timeslots_json``.

The validator gates EditCourseView / CreateCourseView writes to
``CourseRecord.timeslots``. Before it existed, any parseable JSON was
silently persisted; these tests pin down what the validator accepts
and what it rejects so future regressions surface immediately rather
than as malformed catalogue rows in production.
"""
from __future__ import annotations

import pytest

from apps.teacher.forms import (
    TimeslotValidationError,
    timeslots_to_grid,
    validate_timeslots_json,
)


class TestValidateTimeslotsJson:
    def test_empty_string_returns_empty_list(self) -> None:
        assert validate_timeslots_json("") == []

    def test_empty_list_passes(self) -> None:
        assert validate_timeslots_json("[]") == []

    def test_legacy_entry_expands_to_canonical_slots(self) -> None:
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

    def test_legacy_letter_periods_map_to_11_through_15(self) -> None:
        result = validate_timeslots_json(
            '[{"day": 5, "period_start": "A", "period_end": "B"}]',
        )
        assert result == [{"day": 5, "period": 11}, {"day": 5, "period": 12}]

    def test_legacy_letters_c_through_e_are_valid(self) -> None:
        result = validate_timeslots_json(
            '[{"day": 1, "period_start": "C", "period_end": "E"}]',
        )
        assert result == [
            {"day": 1, "period": 13},
            {"day": 1, "period": 14},
            {"day": 1, "period": 15},
        ]

    def test_legacy_reversed_range_is_rejected(self) -> None:
        with pytest.raises(TimeslotValidationError):
            validate_timeslots_json(
                '[{"day": 1, "period_start": "5", "period_end": "3"}]',
            )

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
                '[{"day": 1, "period_start": "F", "period_end": "1"}]',
            )
        # "10" is a grid-only code; the legacy shape never produced it.
        with pytest.raises(TimeslotValidationError):
            validate_timeslots_json(
                '[{"day": 1, "period_start": "1", "period_end": "10"}]',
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


class TestGridShape:
    """The timeslot grid posts ``{"d": 0-6, "p": ["3", "A", ...]}``.

    ``d`` is a zero-based weekday column (0 = Monday → day 1) and each
    ``p`` item is a period code from the grid's 15-row axis
    ('1'..'10', 'A'..'E') mapping to canonical periods 1..15.
    """

    def test_grid_entry_normalises_to_canonical(self) -> None:
        result = validate_timeslots_json('[{"d": 0, "p": ["3", "4"]}]')
        assert result == [
            {"day": 1, "period": 3},
            {"day": 1, "period": 4},
        ]

    def test_grid_letter_and_ten_codes(self) -> None:
        result = validate_timeslots_json('[{"d": 4, "p": ["10", "A", "E"]}]')
        assert result == [
            {"day": 5, "period": 10},
            {"day": 5, "period": 11},
            {"day": 5, "period": 15},
        ]

    def test_grid_rejects_day_out_of_range(self) -> None:
        with pytest.raises(TimeslotValidationError):
            validate_timeslots_json('[{"d": 7, "p": ["1"]}]')
        with pytest.raises(TimeslotValidationError):
            validate_timeslots_json('[{"d": -1, "p": ["1"]}]')

    def test_grid_rejects_unknown_period_code(self) -> None:
        with pytest.raises(TimeslotValidationError):
            validate_timeslots_json('[{"d": 0, "p": ["X"]}]')

    def test_grid_rejects_non_list_or_empty_periods(self) -> None:
        with pytest.raises(TimeslotValidationError):
            validate_timeslots_json('[{"d": 0, "p": "3"}]')
        with pytest.raises(TimeslotValidationError):
            validate_timeslots_json('[{"d": 0, "p": []}]')


class TestCanonicalShape:
    def test_canonical_entry_passes_through(self) -> None:
        result = validate_timeslots_json('[{"day": 2, "period": 5}]')
        assert result == [{"day": 2, "period": 5}]

    def test_canonical_boundary_periods(self) -> None:
        result = validate_timeslots_json(
            '[{"day": 1, "period": 1}, {"day": 7, "period": 15}]',
        )
        assert result == [
            {"day": 1, "period": 1},
            {"day": 7, "period": 15},
        ]

    def test_canonical_rejects_period_out_of_range(self) -> None:
        with pytest.raises(TimeslotValidationError):
            validate_timeslots_json('[{"day": 1, "period": 0}]')
        with pytest.raises(TimeslotValidationError):
            validate_timeslots_json('[{"day": 1, "period": 16}]')

    def test_canonical_rejects_non_int_period(self) -> None:
        with pytest.raises(TimeslotValidationError):
            validate_timeslots_json('[{"day": 1, "period": "3"}]')
        with pytest.raises(TimeslotValidationError):
            validate_timeslots_json('[{"day": 1, "period": true}]')


class TestMixedAndUnknownShapes:
    def test_unrecognised_entry_shape_is_rejected(self) -> None:
        with pytest.raises(TimeslotValidationError):
            validate_timeslots_json('[{"x": "y"}]')

    def test_duplicate_slots_across_shapes_are_deduped(self) -> None:
        result = validate_timeslots_json(
            '[{"day": 1, "period": 3}, {"d": 0, "p": ["3"]}]',
        )
        assert result == [{"day": 1, "period": 3}]


class TestTimeslotsToGrid:
    """DB rows → ``{d, p}`` shape for TimeSlotGrid's ``selected`` option."""

    def test_canonical_rows_group_by_day(self) -> None:
        assert timeslots_to_grid(
            [
                {"day": 1, "period": 4},
                {"day": 1, "period": 3},
                {"day": 5, "period": 11},
            ],
        ) == [
            {"d": 0, "p": ["3", "4"]},
            {"d": 4, "p": ["A"]},
        ]

    def test_extended_metadata_rows_are_read_like_canonical(self) -> None:
        assert timeslots_to_grid(
            [
                {
                    "day": 2,
                    "period": 5,
                    "period_code": "5",
                    "school": "ntnu",
                    "start_time": "12:20",
                    "end_time": "13:10",
                },
            ],
        ) == [{"d": 1, "p": ["5"]}]

    def test_unrecognisable_rows_are_skipped_not_raised(self) -> None:
        # Rendering must survive a bad stored row — this feeds the edit
        # page, so tolerance beats strictness here.
        assert timeslots_to_grid(
            [
                "junk",
                {"day": "x", "period": 3},
                {"day": 9, "period": 3},
                {"day": 1, "period": 99},
                {"day": 1, "period_start": "5", "period_end": "3"},
                None,
            ],
        ) == []

    def test_empty_or_none_input(self) -> None:
        assert timeslots_to_grid([]) == []
        assert timeslots_to_grid(None) == []
