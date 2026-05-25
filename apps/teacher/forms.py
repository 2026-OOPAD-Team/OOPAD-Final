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
import re
from typing import Any

_PERIOD_RE = re.compile(r"^[1-9AB]$")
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
        normalised.append(_validate_one(entry, index))
    return normalised


def _validate_one(entry: Any, index: int) -> dict[str, Any]:
    if not isinstance(entry, dict):
        raise TimeslotValidationError(
            f"timeslots[{index}] 必須是物件，收到 {type(entry).__name__}。",
        )

    day = entry.get("day")
    if not isinstance(day, int) or isinstance(day, bool) or not (
        _MIN_DAY <= day <= _MAX_DAY
    ):
        raise TimeslotValidationError(
            f"timeslots[{index}].day 必須是 {_MIN_DAY}-{_MAX_DAY} 的整數。",
        )

    period_start = entry.get("period_start")
    if not isinstance(period_start, str) or not _PERIOD_RE.match(period_start):
        raise TimeslotValidationError(
            f"timeslots[{index}].period_start 必須是 1-9 / A / B。",
        )

    period_end = entry.get("period_end")
    if not isinstance(period_end, str) or not _PERIOD_RE.match(period_end):
        raise TimeslotValidationError(
            f"timeslots[{index}].period_end 必須是 1-9 / A / B。",
        )

    room = entry.get("room", "")
    if not isinstance(room, str):
        raise TimeslotValidationError(
            f"timeslots[{index}].room 必須是字串。",
        )
    if len(room) > _MAX_ROOM_LEN:
        raise TimeslotValidationError(
            f"timeslots[{index}].room 長度不可超過 {_MAX_ROOM_LEN} 字元。",
        )

    cleaned: dict[str, Any] = {
        "day": day,
        "period_start": period_start,
        "period_end": period_end,
    }
    if room:
        cleaned["room"] = room
    return cleaned
