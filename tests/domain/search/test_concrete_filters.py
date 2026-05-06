"""Tests for concrete FilterStrategy implementations (UC-1)."""

from domain.core.timeslot import TimeSlot
from domain.search.filter_strategy import (
    ConflictFilter,
    GradeDistFilter,
    RatingFilter,
    SearchContext,
    TimeSlotGridFilter,
)


class TestConflictFilter:
    """Test UC-1 conflict detection."""

    def test_removes_conflicting_course(self, student_enrolled_mon3, course_mon3):
        """Courses conflicting with student schedule should be filtered out."""
        f = ConflictFilter()
        context = SearchContext(student=student_enrolled_mon3, extras={})

        result = f.apply([course_mon3], context)
        assert len(result) == 0  # Conflicting course filtered out

    def test_keeps_all_when_no_conflict(self, student_enrolled_mon3, course_tue5):
        """Courses non-conflicting with schedule should pass."""
        f = ConflictFilter()
        context = SearchContext(student=student_enrolled_mon3, extras={})

        result = f.apply([course_tue5], context)
        assert len(result) == 1  # Non-conflicting course passes

    def test_student_none_returns_all(self, course_mon3):
        """When student is None, no conflict possible."""
        f = ConflictFilter()
        context = SearchContext(student=None, extras={})

        result = f.apply([course_mon3], context)
        assert len(result) == 1

    def test_empty_course_list(self, student_enrolled_mon3):
        """Empty list should return empty."""
        f = ConflictFilter()
        context = SearchContext(student=student_enrolled_mon3, extras={})

        result = f.apply([], context)
        assert len(result) == 0


class TestTimeSlotGridFilter:
    """Test time slot grid filtering."""

    def test_keeps_matching_course(self, course_mon3):
        """Course matching selected slot should pass."""
        f = TimeSlotGridFilter()
        context = SearchContext(
            student=None,
            extras={"selected_slots": [TimeSlot(day=1, period=3)]}
        )

        result = f.apply([course_mon3], context)
        assert len(result) == 1

    def test_multi_timeslot_course_matches_any(self, course_mon3_wed3):
        """Course with multiple slots should match if ANY slot selected."""
        f = TimeSlotGridFilter()
        context = SearchContext(
            student=None,
            extras={"selected_slots": [TimeSlot(day=3, period=3)]}  # Wed 3
        )

        result = f.apply([course_mon3_wed3], context)
        assert len(result) == 1

    def test_empty_selected_slots_returns_all(self, course_mon3):
        """Empty selection returns all."""
        f = TimeSlotGridFilter()
        context = SearchContext(student=None, extras={"selected_slots": []})

        result = f.apply([course_mon3], context)
        assert len(result) == 1

    def test_missing_key_returns_all(self, course_mon3):
        """Missing key in extras returns all."""
        f = TimeSlotGridFilter()
        context = SearchContext(student=None, extras={})

        result = f.apply([course_mon3], context)
        assert len(result) == 1

    def test_empty_course_list(self):
        """Empty list returns empty."""
        f = TimeSlotGridFilter()
        context = SearchContext(
            student=None,
            extras={"selected_slots": [TimeSlot(day=1, period=3)]}
        )

        result = f.apply([], context)
        assert len(result) == 0


class TestRatingFilter:
    """Test rating-based filtering."""

    def test_keeps_courses_at_threshold(self):
        """Course with rating >= threshold should pass."""
        # TODO: Create fixture with rating set, skip for now
        pass

    def test_removes_courses_below_threshold(self):
        """Course with rating < threshold should be filtered."""
        # TODO: Create fixture with rating set, skip for now
        pass

    def test_missing_key_returns_all(self, course_mon3):
        """Missing min_rating returns all."""
        f = RatingFilter()
        context = SearchContext(student=None, extras={})

        result = f.apply([course_mon3], context)
        assert len(result) == 1

    def test_empty_course_list(self):
        """Empty list returns empty."""
        f = RatingFilter()
        context = SearchContext(
            student=None,
            extras={"min_rating": 3.5}
        )

        result = f.apply([], context)
        assert len(result) == 0


class TestGradeDistFilter:
    """Test A+ rate filtering."""

    def test_keeps_courses_at_threshold(self):
        """Course with A+ rate >= threshold should pass from fixture."""
        # TODO: Create fixture with grade_dist set, skip for now
        pass

    def test_removes_courses_below_threshold(self):
        """Course with A+ rate < threshold should be filtered out."""
        # TODO: Create fixture with grade_dist set, skip for now
        pass

    def test_missing_key_returns_all(self, course_mon3):
        """Missing min_a_plus_pct returns all."""
        f = GradeDistFilter()
        context = SearchContext(student=None, extras={})

        result = f.apply([course_mon3], context)
        assert len(result) == 1

    def test_empty_course_list(self):
        """Empty list returns empty."""
        f = GradeDistFilter()
        context = SearchContext(
            student=None,
            extras={"min_a_plus_pct": 30}
        )

        result = f.apply([], context)
        assert len(result) == 0
"""Tests for concrete FilterStrategy subclasses (UC-1)."""

from domain.core.timeslot import TimeSlot
from domain.search.filter_strategy import (
    ConflictFilter,
    GradeDistFilter,
    RatingFilter,
    SearchContext,
    TimeSlotGridFilter,
)

# ---------------------------------------------------------------------------
# ConflictFilter
# ---------------------------------------------------------------------------

class TestConflictFilter:
    def test_removes_conflicting_course(self, course_mon3, course_tue5, student_enrolled_mon3):
        ctx = SearchContext(student=student_enrolled_mon3)
        result = ConflictFilter().apply([course_mon3, course_tue5], ctx)
        assert course_mon3 not in result
        assert course_tue5 in result

    def test_keeps_all_when_no_conflict(self, course_tue5, student_enrolled_mon3):
        ctx = SearchContext(student=student_enrolled_mon3)
        result = ConflictFilter().apply([course_tue5], ctx)
        assert result == [course_tue5]

    def test_student_none_returns_all(self, course_mon3, course_tue5):
        ctx = SearchContext(student=None)
        result = ConflictFilter().apply([course_mon3, course_tue5], ctx)
        assert result == [course_mon3, course_tue5]

    def test_empty_course_list(self, student_enrolled_mon3):
        ctx = SearchContext(student=student_enrolled_mon3)
        assert ConflictFilter().apply([], ctx) == []


# ---------------------------------------------------------------------------
# TimeSlotGridFilter
# ---------------------------------------------------------------------------

class TestTimeSlotGridFilter:
    def test_keeps_matching_course(self, course_mon3, course_tue5):
        ctx = SearchContext(student=None, extras={"selected_slots": [TimeSlot(day=1, period=3)]})
        result = TimeSlotGridFilter().apply([course_mon3, course_tue5], ctx)
        assert course_mon3 in result
        assert course_tue5 not in result

    def test_multi_timeslot_course_matches_any(self, course_mon3_wed3, course_tue5):
        ctx = SearchContext(student=None, extras={"selected_slots": [TimeSlot(day=3, period=3)]})
        result = TimeSlotGridFilter().apply([course_mon3_wed3, course_tue5], ctx)
        assert course_mon3_wed3 in result
        assert course_tue5 not in result

    def test_empty_selected_slots_returns_all(self, course_mon3, course_tue5):
        ctx = SearchContext(student=None, extras={"selected_slots": []})
        result = TimeSlotGridFilter().apply([course_mon3, course_tue5], ctx)
        assert result == [course_mon3, course_tue5]

    def test_missing_key_returns_all(self, course_mon3, course_tue5):
        ctx = SearchContext(student=None)
        result = TimeSlotGridFilter().apply([course_mon3, course_tue5], ctx)
        assert result == [course_mon3, course_tue5]

    def test_empty_course_list(self):
        ctx = SearchContext(student=None, extras={"selected_slots": [TimeSlot(day=1, period=1)]})
        assert TimeSlotGridFilter().apply([], ctx) == []


# ---------------------------------------------------------------------------
# RatingFilter
# ---------------------------------------------------------------------------

class TestRatingFilter:
    def test_keeps_courses_at_threshold(self, course_mon3, course_tue5):
        # default get_avg_rating() returns 0.0, threshold 0.0 → all pass
        ctx = SearchContext(student=None, extras={"min_rating": 0.0})
        result = RatingFilter().apply([course_mon3, course_tue5], ctx)
        assert result == [course_mon3, course_tue5]

    def test_removes_courses_below_threshold(self, course_mon3, course_tue5):
        # default 0.0, threshold 3.0 → none pass
        ctx = SearchContext(student=None, extras={"min_rating": 3.0})
        result = RatingFilter().apply([course_mon3, course_tue5], ctx)
        assert result == []

    def test_missing_key_returns_all(self, course_mon3, course_tue5):
        ctx = SearchContext(student=None)
        result = RatingFilter().apply([course_mon3, course_tue5], ctx)
        assert result == [course_mon3, course_tue5]

    def test_empty_course_list(self):
        ctx = SearchContext(student=None, extras={"min_rating": 4.0})
        assert RatingFilter().apply([], ctx) == []


# ---------------------------------------------------------------------------
# GradeDistFilter
# ---------------------------------------------------------------------------

class TestGradeDistFilter:
    def test_keeps_courses_at_threshold(self, course_mon3, course_tue5):
        # default a_plus_pct is 0.0, threshold 0.0 → all pass
        ctx = SearchContext(student=None, extras={"min_a_plus_pct": 0.0})
        result = GradeDistFilter().apply([course_mon3, course_tue5], ctx)
        assert result == [course_mon3, course_tue5]

    def test_removes_courses_below_threshold(self, course_mon3, course_tue5):
        # default 0.0, threshold 20.0 → none pass
        ctx = SearchContext(student=None, extras={"min_a_plus_pct": 20.0})
        result = GradeDistFilter().apply([course_mon3, course_tue5], ctx)
        assert result == []

    def test_missing_key_returns_all(self, course_mon3, course_tue5):
        ctx = SearchContext(student=None)
        result = GradeDistFilter().apply([course_mon3, course_tue5], ctx)
        assert result == [course_mon3, course_tue5]

    def test_empty_course_list(self):
        ctx = SearchContext(student=None, extras={"min_a_plus_pct": 10.0})
        assert GradeDistFilter().apply([], ctx) == []
