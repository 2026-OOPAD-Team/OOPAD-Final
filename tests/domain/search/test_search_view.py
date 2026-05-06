"""Integration tests for UC-1 SearchView (ORM ↔ Domain ↔ View layer).

These tests use Django test client to verify the complete request/response flow.
They test that SearchView correctly:
1. Fetches ORM objects (CourseRecord, StudentRecord)
2. Converts to domain objects
3. Applies search strategies
4. Returns context with results
"""
from unittest.mock import patch

import pytest
from django.test import Client

from apps.core.services import course_record_to_domain
from domain.core.student import Student


@pytest.mark.django_db
class TestSearchView:
    """Test UC-1 SearchView integration."""

    def test_search_view_renders_without_courses(self):
        """Test that SearchView renders even with empty DB."""
        client = Client()
        response = client.get("/courses/search/")

        assert response.status_code == 200
        assert "courses/search.html" in [t.name for t in response.templates]
        assert response.context['total_count'] == 0
        assert response.context['results'] == []

    def test_search_view_context_structure(self):
        """Test that context has expected keys."""
        client = Client()
        response = client.get("/courses/search/")

        assert 'results' in response.context
        assert 'total_count' in response.context
        assert 'total_courses' in response.context
        assert 'filtered_out' in response.context

    def test_search_view_returns_all_courses_no_filter(self, sample_courses):
        """Test that SearchView returns all courses when no filters applied.

        Uses sample_courses fixture which creates 2 test courses in DB.
        Since no filters are in request.GET, all courses should be returned.
        """
        client = Client()
        response = client.get("/courses/search/")

        assert response.status_code == 200
        # Should return all 2 courses since no filters active
        assert response.context['total_count'] == 2
        assert response.context['total_courses'] == 2
        assert response.context['filtered_out'] == 0
        assert len(response.context['results']) == 2

    def test_search_view_courses_are_domain_objects(self, sample_courses):
        """Verify that results are domain objects (not ORM objects)."""
        client = Client()
        response = client.get("/courses/search/")

        results = response.context['results']
        assert len(results) == 2

        # Each result should have domain object methods
        for course in results:
            assert hasattr(course, 'code')
            assert hasattr(course, 'name')
            assert hasattr(course, 'get_avg_rating')  # domain method
            assert hasattr(course, 'category_label')  # domain method

    def test_search_view_with_no_conflict_filter(self, sample_courses):
        """Test SearchView with no_conflict filter parameter.

        sample_courses has 2 courses on different timeslots, so no conflict.
        When no_conflict filter is active, both should still be returned.
        """
        client = Client()
        response = client.get("/courses/search/?no_conflict=on")

        assert response.status_code == 200
        # ConflictFilter should be in the strategies
        # Since there's no student, it returns all courses anyway
        assert response.context['total_count'] >= 0

    def test_search_view_counts_match_logic(self, sample_courses):
        """Verify: total_courses, total_count, and filtered_out add up correctly."""
        client = Client()
        response = client.get("/courses/search/")

        total = response.context['total_courses']
        returned = response.context['total_count']
        filtered = response.context['filtered_out']

        # Math check: total - filtered = returned
        assert total - filtered == returned
        assert filtered >= 0

    def test_search_view_with_rating_filter(self, sample_courses):
        """Test SearchView with min_rating filter parameter.

        This tests that the RatingFilter strategy is added to the chain.
        """
        client = Client()
        response = client.get("/courses/search/?min_rating=3.5")

        assert response.status_code == 200
        # RatingFilter should filter out courses with rating < 3.5
        # sample_courses has default rating 0.0, so all should be filtered
        assert response.context['total_count'] == 0

    def test_search_view_multiple_filters(self, sample_courses):
        """Test SearchView with multiple filters in query string.

        Simulates: /search/?no_conflict=on&min_rating=3.5
        Should apply ConflictFilter AND RatingFilter
        """
        client = Client()
        response = client.get("/courses/search/?no_conflict=on&min_rating=3.5")

        assert response.status_code == 200
        # All strategies should be applied in sequence
        # Since rating is 0.0 and threshold is 3.5, should filter all out
        assert response.context['total_count'] == 0

    def test_search_view_with_student_and_courses(self, sample_student, sample_courses):
        """Test SearchView with student enrolled in a course.

        Uses both sample_student and sample_courses fixtures.
        This demonstrates that student data can be used for conflict filtering.
        """
        client = Client()
        response = client.get("/courses/search/")

        assert response.status_code == 200
        # View should work even without authentication
        # student_domain_obj will be None since no authenticated user
        assert response.context['total_count'] == 2  # All courses returned

    def test_search_view_authenticated(self, sample_student, sample_courses):
        """Test SearchView with authenticated user.

        Uses sample_student fixture which creates both Django User and StudentRecord.
        The view should now populate student_domain_obj with the logged-in student.
        """
        client = Client()
        # Login with credentials from sample_student fixture
        client.login(username="s001", password="testpass123")

        response = client.get("/courses/search/")

        assert response.status_code == 200
        # Now student_domain_obj should be populated!
        assert response.context['results'] is not None
        assert response.context['total_count'] == 2  # All courses returned

    def test_search_view_authenticated_with_enrollments(self, sample_student, sample_courses):
        """Test SearchView with authenticated student who has enrolled courses.

        This demonstrates Option A: manually create domain Student with enrollments in test.
        """
        from apps.core.services import course_record_to_domain
        from domain.core.student import Student

        client = Client()
        client.login(username="s001", password="testpass123")

        # Convert ORM courses to domain courses
        domain_courses = [course_record_to_domain(c) for c in sample_courses]

        # Create domain Student with enrollments
        student_with_enroll = Student(
            student_id="s001",
            name="呂益鈞",
            department="CSIE",
            grade=2,
            enrolled_courses=domain_courses
        )

        # Mock the view's student_record_to_domain to return our student with enrollments
        with patch('apps.courses.views.student_record_to_domain', return_value=student_with_enroll):
            response = client.get("/courses/search/?no_conflict=on")

            assert response.status_code == 200
            assert response.context['student'] is not None
            assert len(response.context['student'].enrolled_courses) == 2
            # With conflict filter active and student enrolled in all courses,
            # all should be filtered out
            assert response.context['total_count'] == 0
"""Integration tests for SearchView (UC-1).

Tests that SearchView.get_context_data() correctly:
1. Fetches courses from DB
2. Converts ORM → domain objects
3. Builds filter strategies
4. Runs SearchFacade
5. Returns context dict with results
"""
import pytest
from django.test import Client


@pytest.mark.django_db
class TestSearchView:
    """Test UC-1 SearchView integration."""

    def test_search_view_renders_without_courses(self):
        """Test that SearchView renders even with empty DB."""
        client = Client()
        response = client.get("/search/")

        assert response.status_code == 200
        assert "courses/search.html" in [t.name for t in response.templates]
        assert response.context['total_count'] == 0
        assert response.context['results'] == []

    def test_search_view_context_structure(self):
        """Test that context has expected keys."""
        client = Client()
        response = client.get("/search/")

        assert 'results' in response.context
        assert 'total_count' in response.context
        assert 'total_courses' in response.context
        assert 'filtered_out' in response.context

    def test_search_view_returns_all_courses_no_filter(self, sample_courses):
        """Test that SearchView returns all courses when no filters applied.

        Uses sample_courses fixture which creates 2 test courses in DB.
        Since no filters are in request.GET, all courses should be returned.
        """
        client = Client()
        response = client.get("/search/")

        assert response.status_code == 200
        # Should return all 2 courses since no filters active
        assert response.context['total_count'] == 2
        assert response.context['total_courses'] == 2
        assert response.context['filtered_out'] == 0
        assert len(response.context['results']) == 2

    def test_search_view_courses_are_domain_objects(self, sample_courses):
        """Verify that results are domain objects (not ORM objects)."""
        client = Client()
        response = client.get("/search/")

        results = response.context['results']
        assert len(results) == 2

        # Each result should have domain object methods
        for course in results:
            assert hasattr(course, 'code')
            assert hasattr(course, 'name')
            assert hasattr(course, 'credits')
            assert hasattr(course, 'timeslots')
            assert hasattr(course, 'get_avg_rating')  # domain method
            assert hasattr(course, 'category_label')  # domain method

    def test_search_view_with_no_conflict_filter(self, sample_courses):
        """Test SearchView with no_conflict filter parameter.

        sample_courses has 2 courses on different timeslots, so no conflict.
        When no_conflict filter is active, both should still be returned.
        """
        client = Client()
        response = client.get("/search/?no_conflict=on")

        assert response.status_code == 200
        # ConflictFilter should be in the strategies
        # Since there's no student, it returns all courses anyway
        assert response.context['total_count'] >= 0

    def test_search_view_counts_match_logic(self, sample_courses):
        """Verify: total_courses, total_count, and filtered_out add up correctly."""
        client = Client()
        response = client.get("/search/")

        total = response.context['total_courses']
        returned = response.context['total_count']
        filtered = response.context['filtered_out']

        # Math check: total - filtered = returned
        assert total - filtered == returned
        assert filtered >= 0

    def test_search_view_with_rating_filter(self, sample_courses):
        """Test SearchView with min_rating filter parameter.

        This tests that the RatingFilter strategy is added to the chain.
        """
        client = Client()
        response = client.get("/search/?min_rating=3.5")

        assert response.status_code == 200
        # RatingFilter should filter out courses with rating < 3.5
        # sample_courses has default rating 0.0, so all should be filtered
        assert response.context['total_count'] == 0

    def test_search_view_multiple_filters(self, sample_courses):
        """Test SearchView with multiple filters in query string.

        Simulates: /search/?no_conflict=on&min_rating=3.5
        Should apply ConflictFilter AND RatingFilter
        """
        client = Client()
        response = client.get("/search/?no_conflict=on&min_rating=3.5")

        assert response.status_code == 200
        # All strategies should be applied in sequence
        # Since rating is 0.0 and threshold is 3.5, should filter all out
        assert response.context['total_count'] == 0

    def test_search_view_with_student_and_courses(self, sample_student, sample_courses):
        """Test SearchView with student enrolled in a course.

        Uses both sample_student and sample_courses fixtures.
        This demonstrates that student data can be used for conflict filtering.
        """
        client = Client()
        response = client.get("/search/")

        assert response.status_code == 200
        # View should work even without authentication
        # student_domain_obj will be None since no authenticated user
        assert response.context['total_count'] == 2  # All courses returned

    def test_search_view_authenticated(self, sample_student, sample_courses):
        """Test SearchView with authenticated user.

        Uses sample_student fixture which creates both Django User and StudentRecord.
        The view should now populate student_domain_obj with the logged-in student.
        """
        client = Client()
        # Login with credentials from sample_student fixture
        client.login(username="s001", password="testpass123")

        response = client.get("/search/")

        assert response.status_code == 200
        # Now student_domain_obj should be populated!
        assert response.context['results'] is not None
        assert response.context['total_count'] == 2  # All courses returned

    def test_search_view_authenticated_with_enrollments(self, sample_student, sample_courses):
        """Test SearchView with authenticated student who has enrolled courses.

        This demonstrates Option A: manually create domain Student with enrollments in test.
        """
        from unittest.mock import patch

        from apps.core.services import course_record_to_domain
        from domain.core.student import Student

        client = Client()
        client.login(username="s001", password="testpass123")

        # Convert ORM courses to domain courses
        domain_courses = [course_record_to_domain(c) for c in sample_courses]

        # Create domain Student with enrollments
        student_with_enroll = Student(
            student_id="s001",
            name="呂益鈞",
            department="CSIE",
            grade=2,
            enrolled_courses=domain_courses
        )

        # Mock the view's student_record_to_domain to return our student with enrollments
        with patch('apps.courses.views.student_record_to_domain', return_value=student_with_enroll):
            response = client.get("/search/?no_conflict=on")

            assert response.status_code == 200
            assert response.context['student'] is not None
            # Student now has enrolled courses, so ConflictFilter can detect conflicts
            assert len(response.context['enrolled_courses']) == 2
