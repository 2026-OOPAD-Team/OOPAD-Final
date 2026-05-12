"""Tests for concrete FilterStrategy implementations (UC-1)."""
from unittest.mock import MagicMock, patch

from domain.core.timeslot import TimeSlot
from domain.search.filter_strategy import (
    CategoryFilter,
    ConflictFilter,
    CreditsFilter,
    DepartmentFilter,
    GradeDistFilter,
    NLQueryCommand,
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

    def test_uc2_day_filter_keeps_matching_course(self, course_mon3):
        """UC-2 NL: ``day=1`` alone keeps courses with at least one Mon slot."""
        f = TimeSlotGridFilter()
        context = SearchContext(student=None, extras={"day": 1})

        result = f.apply([course_mon3], context)
        assert result == [course_mon3]

    def test_uc2_day_filter_drops_non_matching(self, course_mon3, course_tue5):
        """UC-2 NL: ``day=2`` drops Mon courses, keeps Tue courses."""
        f = TimeSlotGridFilter()
        context = SearchContext(student=None, extras={"day": 2})

        result = f.apply([course_mon3, course_tue5], context)
        assert result == [course_tue5]

    def test_uc2_day_with_periods_narrows_further(self, course_mon3, course_tue5):
        """``periods`` further constrains to those exact periods on that day."""
        f = TimeSlotGridFilter()
        context = SearchContext(
            student=None,
            extras={"day": 1, "periods": (3, 4)},
        )

        result = f.apply([course_mon3, course_tue5], context)
        assert result == [course_mon3]  # tue5 wrong day; mon3 in period range

    def test_uc1_and_uc2_intersect_not_union(self, course_mon3, course_tue5):
        """When BOTH UC-1 selected_slots and UC-2 day are set, intersect them.

        Previously the filter did UC-1 OR UC-2 (union); now it requires
        both, so a course matching only one side gets dropped.
        """
        f = TimeSlotGridFilter()
        # UC-2 picks Mon courses; UC-1 grid picks Tue slot. Intersection is empty.
        context = SearchContext(
            student=None,
            extras={
                "day": 1,
                "selected_slots": [TimeSlot(day=2, period=5)],
            },
        )

        result = f.apply([course_mon3, course_tue5], context)
        assert result == []

    def test_uc1_and_uc2_overlap_keeps_overlapping_course(self, course_mon3):
        """If both criteria match the same course, it should pass."""
        f = TimeSlotGridFilter()
        context = SearchContext(
            student=None,
            extras={
                "day": 1,
                "selected_slots": [TimeSlot(day=1, period=3)],
            },
        )

        result = f.apply([course_mon3], context)
        assert result == [course_mon3]


class TestRatingFilter:
    """Test rating-based filtering."""

    def test_keeps_courses_at_threshold(self):
        """Course with rating >= threshold should pass."""
        # Create mock course with high rating
        course_mock = MagicMock()
        course_mock.get_avg_rating.return_value = 4.5

        f = RatingFilter()
        context = SearchContext(
            student=None,
            extras={"min_rating": 4.0}
        )

        result = f.apply([course_mock], context)
        assert len(result) == 1  # High rating course passes threshold

    def test_removes_courses_below_threshold(self):
        """Course with rating < threshold should be filtered."""
        # Create mock course with low rating
        course_mock = MagicMock()
        course_mock.get_avg_rating.return_value = 2.5

        f = RatingFilter()
        context = SearchContext(
            student=None,
            extras={"min_rating": 4.0}
        )

        result = f.apply([course_mock], context)
        assert len(result) == 0  # Low rating course filtered out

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
        """Course with A+ rate >= threshold should pass."""
        # Create mock course with high A+ rate
        course_mock = MagicMock()
        course_mock.get_grade_dist.return_value = {"A+": 40, "A": 30}

        f = GradeDistFilter()
        context = SearchContext(
            student=None,
            extras={"min_a_plus_pct": 30}
        )

        result = f.apply([course_mock], context)
        assert len(result) == 1  # High A+ rate course passes threshold

    def test_removes_courses_below_threshold(self):
        """Course with A+ rate < threshold should be filtered out."""
        # Create mock course with low A+ rate
        course_mock = MagicMock()
        course_mock.get_grade_dist.return_value = {"A+": 10, "A": 40}

        f = GradeDistFilter()
        context = SearchContext(
            student=None,
            extras={"min_a_plus_pct": 30}
        )

        result = f.apply([course_mock], context)
        assert len(result) == 0  # Low A+ rate course filtered out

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


class TestNLQueryCommand:
    """Test UC-2 natural-language query filter."""

    def test_no_query_passes_courses_through(self, course_mon3, course_tue5):
        """When query_string is absent, all courses are returned unchanged."""
        f = NLQueryCommand()
        context = SearchContext(student=None, extras={})

        result = f.apply([course_mon3, course_tue5], context)

        assert result == [course_mon3, course_tue5]

    def test_with_query_calls_mlservice_and_returns_courses(self, course_mon3):
        """MLService.extract_params is called with the query string."""
        f = NLQueryCommand()
        context = SearchContext(student=None, extras={"query_string": "週一必修課"})

        with patch("domain.search.mlservice.MLService.extract_params") as mock_extract:
            mock_extract.return_value = {"day": 1, "category": "required"}
            result = f.apply([course_mon3], context)

        mock_extract.assert_called_once_with("週一必修課")
        assert result == [course_mon3]

    def test_with_query_updates_context_extras(self, course_mon3):
        """Extracted params are merged into context.extras for downstream filters."""
        f = NLQueryCommand()
        context = SearchContext(student=None, extras={"query_string": "3學分必修"})

        with patch("domain.search.mlservice.MLService.extract_params") as mock_extract:
            mock_extract.return_value = {"credits": 3, "category": "required"}
            f.apply([course_mon3], context)

        assert context.extras.get("credits") == 3
        assert context.extras.get("category") == "required"

    def test_empty_course_list(self):
        """Empty input returns empty regardless of query."""
        f = NLQueryCommand()
        context = SearchContext(student=None, extras={"query_string": "選修課"})

        with patch("domain.search.mlservice.MLService.extract_params") as mock_extract:
            mock_extract.return_value = {"category": "elective"}
            result = f.apply([], context)

        assert result == []


class TestCreditsFilter:
    """Test credit-hour filtering."""

    def _course(self, credits: int) -> MagicMock:
        c = MagicMock()
        c.get_credits.return_value = credits
        return c

    def test_keeps_matching_credits(self):
        """Course with exact credit match should pass."""
        f = CreditsFilter()
        context = SearchContext(student=None, extras={"credits": 3})
        result = f.apply([self._course(3), self._course(2)], context)
        assert len(result) == 1
        result[0].get_credits.assert_called()

    def test_no_credits_key_returns_all(self):
        """Missing credits key passes all courses through."""
        f = CreditsFilter()
        context = SearchContext(student=None, extras={})
        result = f.apply([self._course(3)], context)
        assert len(result) == 1

    def test_string_credits_converted(self):
        """String credit value is coerced to int before comparison."""
        f = CreditsFilter()
        context = SearchContext(student=None, extras={"credits": "3"})
        result = f.apply([self._course(3)], context)
        assert len(result) == 1

    def test_empty_list(self):
        f = CreditsFilter()
        context = SearchContext(student=None, extras={"credits": 3})
        assert f.apply([], context) == []


class TestDepartmentFilter:
    """Test department-based filtering."""

    def _course(self, code: str, category_label: str = "必修") -> MagicMock:
        c = MagicMock()
        c.code = code
        c.category_label.return_value = category_label
        return c

    def test_cs_filter_keeps_csie_courses(self):
        f = DepartmentFilter()
        context = SearchContext(student=None, extras={"department": "cs"})
        result = f.apply([self._course("CSIE2030"), self._course("MATH1010")], context)
        assert len(result) == 1

    def test_math_filter_keeps_math_courses(self):
        f = DepartmentFilter()
        context = SearchContext(student=None, extras={"department": "math"})
        result = f.apply([self._course("MATH1010"), self._course("CSIE2030")], context)
        assert len(result) == 1

    def test_general_filter_keeps_gen_ed_courses(self):
        f = DepartmentFilter()
        context = SearchContext(student=None, extras={"department": "general"})
        gen = self._course("GEN001", category_label="通識")
        req = self._course("CSIE2030", category_label="必修")
        result = f.apply([gen, req], context)
        assert len(result) == 1

    def test_no_department_returns_all(self):
        f = DepartmentFilter()
        context = SearchContext(student=None, extras={})
        result = f.apply([self._course("CSIE2030")], context)
        assert len(result) == 1


class TestCategoryFilter:
    """Test required / elective / general-ed category filtering."""

    def _course(self, label: str) -> MagicMock:
        c = MagicMock()
        c.category_label.return_value = label
        return c

    def test_required_keeps_only_required(self):
        f = CategoryFilter()
        context = SearchContext(student=None, extras={"category": "required"})
        result = f.apply([self._course("必修"), self._course("選修")], context)
        assert len(result) == 1

    def test_elective_keeps_non_required_non_gen_ed(self):
        f = CategoryFilter()
        context = SearchContext(student=None, extras={"category": "elective"})
        result = f.apply(
            [self._course("選修"), self._course("必修"), self._course("通識")],
            context
        )
        assert len(result) == 1

    def test_general_keeps_gen_ed(self):
        f = CategoryFilter()
        context = SearchContext(student=None, extras={"category": "general"})
        result = f.apply([self._course("通識"), self._course("必修")], context)
        assert len(result) == 1

    def test_no_category_returns_all(self):
        f = CategoryFilter()
        context = SearchContext(student=None, extras={})
        result = f.apply([self._course("必修"), self._course("選修")], context)
        assert len(result) == 2
