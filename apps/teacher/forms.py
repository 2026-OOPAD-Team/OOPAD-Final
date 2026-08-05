"""Form-shaped validators for the teacher app.

``CourseEditForm`` / ``CourseCreateForm`` gate every teacher-submitted
course field, ``SyllabusAnnouncementForm`` gates the UC-19 announcement
payload, and ``validate_timeslots_json`` gates the JSON ``timeslots``
blob (which no ModelForm field can express).

Before this module existed, the views happily wrote any parseable JSON
shape into ``CourseRecord.timeslots`` (so a teacher could POST
``{"x": "y"}`` and corrupt the field). ``validate_timeslots_json``
enforces a strict schema and raises ``TimeslotValidationError`` on
the first bad entry; the view turns that into a 400 response.

Three timeslot shapes exist in the wild and all are accepted here,
normalised to the canonical DB shape ``{"day": 1-7, "period": 1-15}``:

* grid — ``{"d": 0-6, "p": ["3", "A", ...]}`` as serialised by
  ``static/js/timeslot-grid.js`` ``getSelected()``; ``d`` is a
  zero-based weekday column and each ``p`` item is one of the 15
  period codes ('1'..'10', 'A'..'E').
* canonical — ``{"day": 1-7, "period": 1-15}``, the shape stored in
  ``CourseRecord.timeslots`` and read by ``apps.core.services``.
* legacy — ``{"day", "period_start", "period_end"}`` with codes
  1-9 / A-E (letters map to periods 11-15), the shape the pre-grid
  form posted; ranges expand to one canonical slot per period.
"""
from __future__ import annotations

import json
from typing import Any

from django import forms

from apps.core.models import CourseRecord, SyllabusAnnouncementRecord

_MAX_ROOM_LEN = 50
_MIN_DAY = 1
_MAX_DAY = 7
_MIN_PERIOD = 1
_MAX_PERIOD = 15

# Grid period codes in row order — index + 1 is the canonical period
# int, matching ``TimeConverter.code_to_int`` in
# ``apps.core.management.commands.import_data`` (period "0" excluded).
_PERIOD_CODES: tuple[str, ...] = (
    "1", "2", "3", "4", "5", "6", "7", "8", "9", "10",
    "A", "B", "C", "D", "E",
)
_PERIOD_CODE_TO_INT: dict[str, int] = {
    code: index + 1 for index, code in enumerate(_PERIOD_CODES)
}
_INT_TO_PERIOD_CODE: dict[int, str] = {
    index + 1: code for index, code in enumerate(_PERIOD_CODES)
}
# The legacy form's period axis never had "10" (it jumped 1-9 then A/B;
# C-E appear in old rows for evening classes) — keep rejecting "10" so
# a malformed legacy payload doesn't silently pass as period 10.
_LEGACY_PERIOD_CODE_TO_INT: dict[str, int] = {
    code: value
    for code, value in _PERIOD_CODE_TO_INT.items()
    if code != "10"
}

# Upper bound of the Postgres ``smallint`` column that backs every
# ``PositiveSmallIntegerField``. It has to be spelled out here: a
# ModelForm-derived field takes its ``max_value`` from
# ``connection.ops.integer_field_range``, and SQLite reports the full
# 64-bit range for positive integer columns — so in dev/test the bound
# would be ``None`` and only production Postgres would reject the value,
# with a raw 500.
_MAX_SMALLINT = 32767


class CourseEditForm(forms.ModelForm):
    """Validate the teacher-editable ``CourseRecord`` fields.

    The edit / create views used to assign ``request.POST`` straight
    onto the model and ``save(update_fields=...)`` without a
    ``full_clean``, so over-length strings, out-of-range integers, a
    ``category`` outside the model's choices and an empty course name
    all passed on SQLite and blew up as ``DataError`` /
    ``IntegrityError`` on production Postgres. Widths and choices are
    read off the model, so a future migration keeps this in step.
    """

    credits = forms.IntegerField(
        min_value=0, max_value=_MAX_SMALLINT, label="學分數",
    )
    capacity = forms.IntegerField(
        min_value=0, max_value=_MAX_SMALLINT, label="修課上限",
    )
    reserved_capacity = forms.IntegerField(
        min_value=0, max_value=_MAX_SMALLINT, label="本系保留名額",
    )
    external_capacity = forms.IntegerField(
        min_value=0, max_value=_MAX_SMALLINT, label="外系開放",
    )

    class Meta:
        model = CourseRecord
        fields = [
            "name",
            "english_name",
            "credits",
            "category",
            "classroom",
            "capacity",
            "reserved_capacity",
            "external_capacity",
            "add_rule",
            "contact_email",
            "office",
            "office_hours",
            "applicable_weeks",
            "description",
        ]
        labels = {
            "name": "中文課名",
            "english_name": "英文課名",
            "category": "課程類別",
            "classroom": "教室",
            "add_rule": "加簽規則",
            "contact_email": "教師 e-mail",
            "office": "辦公室",
            "office_hours": "Office Hours",
            "applicable_weeks": "適用週次",
            "description": "課程描述",
        }


class CourseCreateForm(CourseEditForm):
    """``CourseEditForm`` plus the course code.

    Only the create form may set ``code`` — the edit template renders
    that input read-only and ``EditCourseView`` never writes it.
    """

    class Meta(CourseEditForm.Meta):
        fields = ["code", *CourseEditForm.Meta.fields]
        labels = {**CourseEditForm.Meta.labels, "code": "課號"}


# Every option ``templates/teacher/syllabus.html`` renders as *enabled*,
# and nothing else. The template hand-writes its <option> / <input> tags
# (same style as templates/teacher/edit.html), so these tuples are the
# server-side mirror of that markup — widen them here and in the
# template together, never in only one place.
_ANNOUNCEMENT_CHANGE_TYPES: tuple[str, ...] = ("grading", "material")
# ``following`` / ``both`` need a Follow model that does not exist, so the
# template renders them disabled; a disabled <option> never posts.
_ANNOUNCEMENT_NOTIFY_TARGETS: tuple[str, ...] = ("enrolled",)
_DEFAULT_NOTIFY_TARGET = "enrolled"
# ``email`` / ``calendar`` / ``course_page`` deliver nothing (F13) and are
# rendered disabled; accepting them would stamp a badge claiming a
# delivery that never happened.
_ANNOUNCEMENT_CHANNELS: tuple[str, ...] = ("app",)

# ``content`` is a ``TextField`` with no database bound. This is a sanity
# ceiling, not a schema constraint — an announcement is a paragraph or
# two, and an unbounded body would be pasted into every enrolled
# student's notification feed.
_MAX_ANNOUNCEMENT_CONTENT_LEN = 20000

_EMPTY_CONTENT_MESSAGE = "公告內容不可為空白，請輸入要通知學生的內容。"


class SyllabusAnnouncementForm(forms.ModelForm):
    """Validate the UC-19 syllabus announcement payload.

    ``SyllabusView.post`` used to pass ``request.POST["change_type"]``
    and ``request.POST["notify_target"]`` straight to
    ``DjangoAnnouncementObserver``, which wrote them into
    ``SyllabusAnnouncementRecord`` — two ``CharField(max_length=32)``
    columns — with no form and no ``full_clean``. A 500-character POST
    therefore redirected with ``?published=1`` on SQLite and raised
    ``DataError`` on production Postgres, losing the announcement the
    teacher had just written. ``notify_target`` was also never re-checked
    against its allowed set, so a crafted value silently changed the
    audience stamped on the row.

    ``change_type`` / ``notify_target`` / ``channels`` are therefore
    ``ChoiceField``s over the options the template actually offers, which
    is strictly tighter than the 32-character columns behind them: a
    value too long to fit is, by definition, not one of the listed
    options. ``content`` is the free-text body — a ``TextField`` with no
    database bound — so it carries a required check and a sanity ceiling.
    """

    change_type = forms.ChoiceField(
        choices=[(value, value) for value in _ANNOUNCEMENT_CHANGE_TYPES],
        label="公告類型",
        error_messages={
            "required": "請選擇公告類型。",
            "invalid_choice": "公告類型不在可選清單中，請重新選擇。",
        },
    )
    notify_target = forms.ChoiceField(
        choices=[(value, value) for value in _ANNOUNCEMENT_NOTIFY_TARGETS],
        required=False,
        label="通知對象",
        error_messages={
            "invalid_choice": "通知對象不在可選清單中，目前僅開放通知已選課學生。",
        },
    )
    channels = forms.MultipleChoiceField(
        choices=[(value, value) for value in _ANNOUNCEMENT_CHANNELS],
        required=False,
        label="發布通道",
        error_messages={
            "invalid_choice": "發布通道不在可選清單中，目前僅開放站內通知。",
            "invalid_list": "發布通道格式不正確。",
        },
    )
    content = forms.CharField(
        max_length=_MAX_ANNOUNCEMENT_CONTENT_LEN,
        label="公告內容",
        error_messages={"required": _EMPTY_CONTENT_MESSAGE},
    )

    class Meta:
        model = SyllabusAnnouncementRecord
        fields = ["change_type", "notify_target", "content"]

    def clean_notify_target(self) -> str:
        """An omitted select keeps the model default, an unknown one fails.

        The old handler read
        ``request.POST.get("notify_target", "enrolled")``, so "field
        absent" has always meant "the default audience" — only a value
        that is *present and unknown* is a crafted payload, and the
        ``ChoiceField`` has already rejected that by the time this runs.
        """
        return self.cleaned_data["notify_target"] or _DEFAULT_NOTIFY_TARGET


class TimeslotValidationError(ValueError):
    """Raised when ``request.POST["timeslots"]`` is malformed.

    Subclasses ``ValueError`` so callers that just want the message can
    catch ``ValueError`` without importing this module.
    """


def period_int_to_code(period: int) -> str | None:
    """Map a canonical period int (1-15) to its grid code, else None."""
    return _INT_TO_PERIOD_CODE.get(period)


def validate_timeslots_json(raw: str) -> list[dict[str, Any]]:
    """Parse + validate a timeslots POST payload.

    Args:
        raw: The raw string value pulled from ``request.POST``.

    Returns:
        A list of canonical ``{"day", "period"(, "room")}`` dicts safe
        to assign to ``CourseRecord.timeslots``. Duplicate
        (day, period) pairs are collapsed to the first occurrence.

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
    seen: set[tuple[int, int]] = set()
    for index, entry in enumerate(parsed):
        for slot in _validate_one(entry, index):
            key = (slot["day"], slot["period"])
            if key in seen:
                continue
            seen.add(key)
            normalised.append(slot)
    return normalised


def timeslots_to_grid(timeslots: list[Any]) -> list[dict[str, Any]]:
    """Convert stored ``CourseRecord.timeslots`` rows to the grid shape.

    The edit template feeds the result straight into
    ``TimeSlotGrid({selected: ...})``, which only understands
    ``{"d": 0-6, "p": [codes]}``. Tolerant by design: this renders a
    stored row, so unrecognisable entries are skipped rather than
    raised — a bad row must not take down the whole edit page.

    Handles both the canonical ``{"day", "period"}`` shape and the
    legacy ``{"day", "period_start", "period_end"}`` shape that the
    pre-grid form wrote to the DB.
    """
    periods_by_day: dict[int, set[int]] = {}
    for entry in timeslots or []:
        if not isinstance(entry, dict):
            continue
        day = entry.get("day")
        if not isinstance(day, int) or isinstance(day, bool) or not (
            _MIN_DAY <= day <= _MAX_DAY
        ):
            continue

        periods: list[int] = []
        period = entry.get("period")
        if (
            isinstance(period, int)
            and not isinstance(period, bool)
            and _MIN_PERIOD <= period <= _MAX_PERIOD
        ):
            periods.append(period)
        else:
            start_code = entry.get("period_start")
            end_code = entry.get("period_end")
            start = (
                _LEGACY_PERIOD_CODE_TO_INT.get(start_code)
                if isinstance(start_code, str) else None
            )
            end = (
                _LEGACY_PERIOD_CODE_TO_INT.get(end_code)
                if isinstance(end_code, str) else None
            )
            if start is not None and end is not None and start <= end:
                periods.extend(range(start, end + 1))

        if periods:
            periods_by_day.setdefault(day - 1, set()).update(periods)

    return [
        {"d": d, "p": [_INT_TO_PERIOD_CODE[p] for p in sorted(periods)]}
        for d, periods in sorted(periods_by_day.items())
    ]


def _validate_one(entry: Any, index: int) -> list[dict[str, Any]]:
    if not isinstance(entry, dict):
        raise TimeslotValidationError(
            f"timeslots[{index}] 必須是物件，收到 {type(entry).__name__}。",
        )

    if "d" in entry or "p" in entry:
        return _validate_grid_entry(entry, index)
    if "period" in entry:
        return [_validate_canonical_entry(entry, index)]
    if "period_start" in entry or "period_end" in entry:
        return _validate_legacy_entry(entry, index)

    raise TimeslotValidationError(
        f"timeslots[{index}] 缺少可辨識的時段欄位"
        "（d/p、day/period 或 day/period_start/period_end）。",
    )


def _validate_day(value: Any, label: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not (
        _MIN_DAY <= value <= _MAX_DAY
    ):
        raise TimeslotValidationError(
            f"{label} 必須是 {_MIN_DAY}-{_MAX_DAY} 的整數。",
        )
    return value


def _validate_room(entry: dict[str, Any], index: int) -> str:
    room = entry.get("room", "")
    if not isinstance(room, str):
        raise TimeslotValidationError(
            f"timeslots[{index}].room 必須是字串。",
        )
    if len(room) > _MAX_ROOM_LEN:
        raise TimeslotValidationError(
            f"timeslots[{index}].room 長度不可超過 {_MAX_ROOM_LEN} 字元。",
        )
    return room


def _validate_grid_entry(entry: dict[str, Any], index: int) -> list[dict[str, Any]]:
    d = entry.get("d")
    if not isinstance(d, int) or isinstance(d, bool) or not (0 <= d <= 6):
        raise TimeslotValidationError(
            f"timeslots[{index}].d 必須是 0-6 的整數。",
        )

    codes = entry.get("p")
    if not isinstance(codes, list) or not codes:
        raise TimeslotValidationError(
            f"timeslots[{index}].p 必須是非空陣列。",
        )

    slots: list[dict[str, Any]] = []
    for code in codes:
        period = _PERIOD_CODE_TO_INT.get(code) if isinstance(code, str) else None
        if period is None:
            raise TimeslotValidationError(
                f"timeslots[{index}].p 含有無效節次代碼 {code!r}"
                "（允許 1-10 / A-E）。",
            )
        slots.append({"day": d + 1, "period": period})
    return slots


def _validate_canonical_entry(entry: dict[str, Any], index: int) -> dict[str, Any]:
    day = _validate_day(entry.get("day"), f"timeslots[{index}].day")

    period = entry.get("period")
    if not isinstance(period, int) or isinstance(period, bool) or not (
        _MIN_PERIOD <= period <= _MAX_PERIOD
    ):
        raise TimeslotValidationError(
            f"timeslots[{index}].period 必須是 {_MIN_PERIOD}-{_MAX_PERIOD} 的整數。",
        )

    room = _validate_room(entry, index)
    cleaned: dict[str, Any] = {"day": day, "period": period}
    if room:
        cleaned["room"] = room
    return cleaned


def _validate_legacy_entry(entry: dict[str, Any], index: int) -> list[dict[str, Any]]:
    day = _validate_day(entry.get("day"), f"timeslots[{index}].day")

    def legacy_period(field: str) -> int:
        code = entry.get(field)
        period = (
            _LEGACY_PERIOD_CODE_TO_INT.get(code)
            if isinstance(code, str)
            else None
        )
        if period is None:
            raise TimeslotValidationError(
                f"timeslots[{index}].{field} 必須是 1-9 / A-E。",
            )
        return period

    period_start = legacy_period("period_start")
    period_end = legacy_period("period_end")
    if period_end < period_start:
        raise TimeslotValidationError(
            f"timeslots[{index}].period_end 不可早於 period_start。",
        )

    room = _validate_room(entry, index)
    slots: list[dict[str, Any]] = []
    for period in range(period_start, period_end + 1):
        slot: dict[str, Any] = {"day": day, "period": period}
        if room:
            slot["room"] = room
        slots.append(slot)
    return slots
