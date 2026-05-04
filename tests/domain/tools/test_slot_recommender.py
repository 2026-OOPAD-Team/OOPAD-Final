"""Behavior tests for SlotRecommender (UC-10)."""
from domain.core.course import RequiredCourse
from domain.core.teacher import Teacher
from domain.core.timeslot import TimeSlot
from domain.tools.slot_recommender import SlotRecommender


def _course(code: str, slots: tuple[TimeSlot, ...], teacher: Teacher) -> RequiredCourse:
    return RequiredCourse(
        code=code,
        name=code,
        credits=3,
        timeslots=slots,
        prereqs=(),
        teacher=teacher,
    )


class _RatedCourse(RequiredCourse):
    """RequiredCourse subclass that injects a fixed rating for testing."""

    def __init__(self, *args: object, _rating: float, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        object.__setattr__(self, "_rating", _rating)

    def get_avg_rating(self) -> float:
        return object.__getattribute__(self, "_rating")


def _rated_course(
    code: str, slots: tuple[TimeSlot, ...], teacher: Teacher, rating: float
) -> _RatedCourse:
    return _RatedCourse(
        code=code,
        name=code,
        credits=3,
        timeslots=slots,
        prereqs=(),
        teacher=teacher,
        _rating=rating,
    )


def test_recommend_no_catalog_returns_empty() -> None:
    r = SlotRecommender()
    result = r.recommend(student=None, empty_slots=[])
    assert result == []


def test_recommend_empty_catalog_returns_empty(
    teacher: Teacher, slot_mon_3: TimeSlot
) -> None:
    r = SlotRecommender(course_catalog=[])
    result = r.recommend(student=None, empty_slots=[slot_mon_3])
    assert result == []


def test_recommend_filters_to_courses_in_empty_slots(
    teacher: Teacher, slot_mon_3: TimeSlot, slot_tue_3: TimeSlot
) -> None:
    course_in = _course("IN", (slot_mon_3,), teacher)
    course_out = _course("OUT", (slot_tue_3,), teacher)
    r = SlotRecommender(course_catalog=[course_in, course_out])
    result = r.recommend(student=None, empty_slots=[slot_mon_3])
    codes = [c.code for c in result]
    assert "IN" in codes
    assert "OUT" not in codes


def test_recommend_sorts_by_rating_descending(
    teacher: Teacher, slot_mon_3: TimeSlot
) -> None:
    high = _rated_course("HIGH", (slot_mon_3,), teacher, rating=4.5)
    low = _rated_course("LOW", (slot_mon_3,), teacher, rating=2.5)
    r = SlotRecommender(course_catalog=[low, high])
    result = r.recommend(student=None, empty_slots=[slot_mon_3])
    assert result[0].code == "HIGH"
    assert result[1].code == "LOW"


def test_recommend_no_empty_slots_returns_nothing(
    teacher: Teacher, slot_mon_3: TimeSlot
) -> None:
    c = _course("C", (slot_mon_3,), teacher)
    r = SlotRecommender(course_catalog=[c])
    result = r.recommend(student=None, empty_slots=[])
    assert result == []


def test_recommend_course_matching_any_empty_slot_is_included(
    teacher: Teacher, slot_mon_3: TimeSlot, slot_mon_4: TimeSlot, slot_tue_3: TimeSlot
) -> None:
    # Course spans two slots; one matches empty_slots -> should be included
    multi_slot_course = _course("MULTI", (slot_mon_3, slot_tue_3), teacher)
    r = SlotRecommender(course_catalog=[multi_slot_course])
    result = r.recommend(student=None, empty_slots=[slot_tue_3])
    assert len(result) == 1
    assert result[0].code == "MULTI"
