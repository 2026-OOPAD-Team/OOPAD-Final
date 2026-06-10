"""Form-shaped validators for the teacher app.

Kept lightweight (no ``django.forms.Form`` boilerplate) because the
EditCourseView / CreateCourseView read straight from ``request.POST``
and the only field that needs structured validation is the JSON
``timeslots`` blob — everything else is plain string / int coercion.

Before this module existed, the views happily wrote any parseable JSON
shape into ``CourseRecord.timeslots`` (so a teacher could POST
``{"x": "y"}`` and corrupt the field). ``validate_timeslots_json``
enforces a strict schema and raises ``TimeslotValidationError`` on
the first bad entry; the view turns that into a 400 response.
"""
from __future__ import annotations

import json
from typing import Any

_MIN_PERIOD = 1
_MAX_PERIOD = 15
_PERIOD_LETTERS = {"A": 11, "B": 12, "C": 13, "D": 14, "E": 15}
_MAX_ROOM_LEN = 50
_MIN_DAY = 1
_MAX_DAY = 7


class TimeslotValidationError(ValueError):
    """Raised when ``request.POST["timeslots"]`` is malformed.

    Subclasses ``ValueError`` so callers that just want the message can
    catch ``ValueError`` without importing this module.
    """


def validate_timeslots_json(raw: str) -> list[dict[str, Any]]:
    """Parse + validate a timeslots POST payload.

    Args:
        raw: The raw string value pulled from ``request.POST``.

    Returns:
        A list of normalised timeslot dicts safe to assign to
        ``CourseRecord.timeslots``.

    Raises:
        TimeslotValidationError: Any structural problem — the JSON is
            unparseable, isn't a list, or one of the entries fails the
            day / period / room rules.
    """
    if raw is None or raw == "":
        return []

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise TimeslotValidationError(f"timeslots 不是合法 JSON：{exc.msg}") from exc

    if not isinstance(parsed, list):
        raise TimeslotValidationError("timeslots 必須是陣列。")

    normalised: list[dict[str, Any]] = []
    for index, entry in enumerate(parsed):
        normalised.extend(_validate_one(entry, index))
    return normalised


def _validate_one(entry: Any, index: int) -> list[dict[str, Any]]:
    if not isinstance(entry, dict):
        raise TimeslotValidationError(
            f"timeslots[{index}] 必須是物件，收到 {type(entry).__name__}。",
        )

    day = _normalise_day(entry, index)

    if "period" in entry:
        period = _normalise_period(entry.get("period"), f"timeslots[{index}].period")
        return [{"day": day, "period": period}]

    if "p" in entry:
        periods = entry.get("p")
        if not isinstance(periods, list) or not periods:
            raise TimeslotValidationError(f"timeslots[{index}].p 必須是非空陣列。")

        result = []
        for period_index, period in enumerate(periods):
            result.append({
                "day": day,
                "period": _normalise_period(
                    period,
                    f"timeslots[{index}].p[{period_index}]",
                ),
            })
        return result

    period_start = _normalise_period(
        entry.get("period_start"),
        f"timeslots[{index}].period_start",
    )
    period_end = _normalise_period(
        entry.get("period_end"),
        f"timeslots[{index}].period_end",
    )

    if period_end < period_start:
        raise TimeslotValidationError(
            f"timeslots[{index}].period_end 不可早於 period_start。",
        )

    room = entry.get("room", "")
    if not isinstance(room, str):
        raise TimeslotValidationError(f"timeslots[{index}].room 必須是字串。")

    if len(room) > _MAX_ROOM_LEN:
        raise TimeslotValidationError(
            f"timeslots[{index}].room 長度不可超過 {_MAX_ROOM_LEN} 字元。",
        )

    result = []
    for period in range(period_start, period_end + 1):
        item = {"day": day, "period": period}
        if room:
            item["room"] = room
        result.append(item)

    return result
def _normalise_day(entry: dict[str, Any], index: int) -> int:
    if "d" in entry:
        raw_day = entry.get("d")
        if isinstance(raw_day, str) and raw_day.isdecimal():
            raw_day = int(raw_day)

        if isinstance(raw_day, int) and not isinstance(raw_day, bool) and 0 <= raw_day <= 6:
            return raw_day + 1
    else:
        raw_day = entry.get("day")

        if (
            "p" in entry
            and isinstance(raw_day, int)
            and not isinstance(raw_day, bool)
            and 0 <= raw_day <= 6
        ):
            return raw_day + 1

    if not isinstance(raw_day, int) or isinstance(raw_day, bool) or not (
        _MIN_DAY <= raw_day <= _MAX_DAY
    ):
        raise TimeslotValidationError(
            f"timeslots[{index}].day 必須是 {_MIN_DAY}-{_MAX_DAY} 的整數。",
        )

    return raw_day


def _normalise_period(value: Any, field_name: str) -> int:
    if isinstance(value, bool):
        raise TimeslotValidationError(
            f"{field_name} 必須是 {_MIN_PERIOD}-{_MAX_PERIOD} 的整數或 A-E。",
        )

    if isinstance(value, int):
        period = value
    elif isinstance(value, str):
        value = value.strip().upper()

        if value in _PERIOD_LETTERS:
            period = _PERIOD_LETTERS[value]
        else:
            try:
                period = int(value)
            except ValueError as exc:
                raise TimeslotValidationError(
                    f"{field_name} 必須是 {_MIN_PERIOD}-{_MAX_PERIOD} 的整數或 A-E。",
                ) from exc
    else:
        raise TimeslotValidationError(
            f"{field_name} 必須是 {_MIN_PERIOD}-{_MAX_PERIOD} 的整數或 A-E。",
        )

    if not (_MIN_PERIOD <= period <= _MAX_PERIOD):
        raise TimeslotValidationError(
            f"{field_name} 必須是 {_MIN_PERIOD}-{_MAX_PERIOD} 的整數或 A-E。",
        )

    return period
