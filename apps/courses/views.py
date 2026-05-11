"""Group A views — UC-1 course search, UC-2 natural-language search.

Owner: 呂益鈞
"""
import json

from django.core.serializers.json import DjangoJSONEncoder
from django.views.generic import TemplateView

from apps.core.models import CourseRecord, StudentCourseEnrollmentRecord, StudentRecord
from apps.core.services import course_record_to_domain, student_record_to_domain
from apps.core.views import MobileAwareView
from domain.core.student import Student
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
from domain.search.search_facade import SearchFacade


def course_to_dict(course):
    """Convert domain Course object to dictionary for JSON serialization."""
    return {
        'id': course.code,
        'name': course.name,
        'teacher': course.teacher.name,
        'credits': course.credits,
        'slots': [
            {'d': slot.day, 'p': slot.period}
            for slot in course.timeslots
        ]
    }


def course_to_card_dict(course, course_record=None):
    """Convert domain Course to card display format for search results.

    Args:
        course: Domain course object
        course_record: Optional ORM CourseRecord for additional data

    Returns:
        Dictionary with all fields needed for template rendering
    """
    # Format timeslots for display
    day_map = {1: '一', 2: '二', 3: '三', 4: '四', 5: '五', 6: '六', 7: '日'}
    slots_display = ', '.join([
        f"週{day_map.get(slot.day, slot.day)} {slot.period}節"
        for slot in course.timeslots
    ])

    # Get grade distribution info (default empty)
    grade_dist = course.get_grade_dist()
    a_plus_pct = int(grade_dist.a_plus_pct) if grade_dist else 0

    # Calculate rating scores
    rating_teach = course.get_avg_rating()
    rating_content = course.get_avg_rating()
    rating_grade = course.get_avg_rating()

    # Helper function to get rating color
    def get_rating_color(rating):
        if rating >= 4:
            return 'var(--success-500)'
        elif rating >= 3:
            return 'var(--accent-500)'
        else:
            return 'var(--danger-500)'

    # Calculate percentages for progress bar display (0-100%)
    rating_teach_pct = int((rating_teach / 5) * 100) if rating_teach else 0
    rating_content_pct = int((rating_content / 5) * 100) if rating_content else 0
    rating_grade_pct = int((rating_grade / 5) * 100) if rating_grade else 0

    return {
        'code': course.code,
        'name': course.name,
        'teacher_name': course.teacher.name,
        'credits': course.credits,
        'category': course.category_label(),
        'timeslots_display': slots_display,
        'rating': course.get_avg_rating(),
        'a_plus_pct': a_plus_pct,
        'show_aplus_badge': a_plus_pct >= 30,
        # Placeholder for enrollment (would need additional data source)
        'enrolled': 45,
        'capacity': 60,
        # Rating breakdown scores
        'rating_teach': rating_teach,
        'rating_content': rating_content,
        'rating_grade': rating_grade,
        # Rating percentages for progress bar width (0-100)
        'rating_teach_pct': rating_teach_pct,
        'rating_content_pct': rating_content_pct,
        'rating_grade_pct': rating_grade_pct,
        # Rating colors (pre-computed, no template logic needed)
        'rating_teach_color': get_rating_color(rating_teach),
        'rating_content_color': get_rating_color(rating_content),
        'rating_grade_color': get_rating_color(rating_grade),
    }


class HomeView(MobileAwareView):
    """P0 home / dashboard."""
    template_name = "courses/home.html"

# apps/courses/views.py
class BaseCourseView(MobileAwareView):
    """Base class to share logic between Search and NLSearch."""

    def _get_student_domain(self) -> Student | None:
        """Encapsulates student record retrieval and domain object creation."""
        if not self.request.user.is_authenticated:
            return None

        try:
            student_record = StudentRecord.objects.get(student_id=self.request.user.username)

            # Fetch currently enrolled/planned courses
            enrollments = (
                StudentCourseEnrollmentRecord.objects.filter(
                    student=student_record,
                    status__in=['planned', 'enrolled']
                ).select_related("course__teacher")
            )
            enrolled_courses = [course_record_to_domain(e.course) for e in enrollments]

            # Return the domain Student object
            return Student(
                student_id=student_record.student_id,
                name=student_record.name,
                department=student_record.department,
                grade=student_record.grade,
                enrolled_courses=enrolled_courses,
            )
        except StudentRecord.DoesNotExist:
            return None


class SearchView(BaseCourseView):
    """UC-1: course search with TimeSlot Grid + filters."""
    template_name = "courses/search.html"

    def get_context_data(self, **kwargs):
        """Build search results context.

        Flow:
        1. Fetch all courses from DB
        2. Convert ORM → domain objects
        3. Extract filter params from request.GET
        4. Build strategies list based on params
        5. Create SearchContext
        6. Run SearchFacade to filter courses
        7. Return context with results
        """
        context = super().get_context_data(**kwargs)

        # STEP 1: Fetch all courses from DB and convert to domain objects
        all_course_records = CourseRecord.objects.all()
        all_courses = [course_record_to_domain(r) for r in all_course_records]
        # for c in all_courses:
        #     print(c.timeslots)

        # STEP 2: Get the logged-in student (if exists)
        # Convert StudentRecord to domain Student object

        student_domain_obj = self._get_student_domain()  # Reused logic

        # STEP 3: Extract filter params from request.GET
        min_rating = self.request.GET.get('min_rating')
        min_a_plus_pct = self.request.GET.get('min_a_plus_pct')

        # Extract department filters if provided
        selected_department = self.request.GET.get('department')
        selected_credits = self.request.GET.get('credits')
        max_workload = self.request.GET.get('max_workload')

        # Parse time slot grid selection from request (format: "1_3,2_5")
        selected_slots_str = self.request.GET.get('selected_slots', '')

        selected_slots = []
        if selected_slots_str:
            for slot_pair in selected_slots_str.split(','):
                if slot_pair:
                    day, period = map(int, slot_pair.split('_'))
                    selected_slots.append(TimeSlot(day=day+1, period=period))
        # STEP 4: Build strategies based on requested filters
        print(selected_slots)
        strategies = []

        if self.request.GET.get('no_conflict'):
            strategies.append(ConflictFilter())

        if selected_slots:
            strategies.append(TimeSlotGridFilter())

        if min_rating:
            strategies.append(RatingFilter())

        if min_a_plus_pct:
            strategies.append(GradeDistFilter())

        if selected_department:
            strategies.append(DepartmentFilter())

        if selected_credits:
            strategies.append(CreditsFilter())

        # STEP 5: Build extras dict for SearchContext
        extras = {
            'selected_slots': selected_slots,
            'min_rating': float(min_rating) if min_rating else None,
            'min_a_plus_pct': float(min_a_plus_pct) if min_a_plus_pct else None,
            'department': selected_department,
            'credits': selected_credits,
        }

        # STEP 6: Create SearchContext
        search_context = SearchContext(
            student=student_domain_obj,
            extras=extras
        )

        # STEP 7: Run the search using SearchFacade
        facade = SearchFacade(strategies=strategies)
        results = facade.search(all_courses, search_context)

        # STEP 8: Pass results to template context
        # Convert domain courses to card display format
        results_cards = [course_to_card_dict(course) for course in results]

        # Return BOTH domain objects (for tests) and card dicts (for template)
        context['results'] = results  # Domain objects for test assertions
        context['results_cards'] = results_cards  # Card dicts for template rendering
        context['total_count'] = len(results)
        context['total_courses'] = len(all_courses)
        context['filtered_out'] = len(all_courses) - len(results)
        context['student'] = student_domain_obj  # The logged-in student

        # Pass enrolled courses to template (both domain objects and JSON)
        enrolled_list = student_domain_obj.enrolled_courses if student_domain_obj else []
        context['enrolled_courses'] = enrolled_list
        context['enrolled_courses_json'] = json.dumps(
            [course_to_dict(c) for c in enrolled_list],
            cls=DjangoJSONEncoder
        )

        # Pass filter chips to template (for dynamic rendering)
        min_rating_check = min_rating and float(min_rating) >= 4.0
        min_aplus_check = min_a_plus_pct and float(min_a_plus_pct) >= 30
        max_workload_check = max_workload and float(max_workload) <= 3.5

        context['filter_chips'] = [
            # Department filters
            {
                'label': '資工系',
                'type': 'department',
                'value': 'cs',
                'selected': selected_department == 'cs',
            },
            {
                'label': '通識',
                'type': 'department',
                'value': 'general',
                'selected': selected_department == 'general',
            },
            {
                'label': '數學系',
                'type': 'department',
                'value': 'math',
                'selected': selected_department == 'math',
            },
            # Credit filters
            {
                'label': '3 學分',
                'type': 'credits',
                'value': 3,
                'selected': selected_credits == '3',
            },
            {
                'label': '2 學分',
                'type': 'credits',
                'value': 2,
                'selected': selected_credits == '2',
            },
            # Rating filters
            {
                'label': '評分 ≥ 4.0',
                'type': 'rating',
                'value': 4.0,
                'selected': min_rating_check,
            },
            # A+ rate filters
            {
                'label': 'A+ 率 ≥ 30%',
                'type': 'aplus',
                'value': 30,
                'selected': min_aplus_check,
            },
            # Other filters
            {
                'label': '負擔 ≤ 3.5',
                'type': 'workload',
                'value': 3.5,
                'selected': max_workload_check,
            },
        ]

        # In views.py
        results = facade.search(all_courses, search_context)
        # print(f"DEBUG: All: {len(all_courses)}, Results: {len(results)}, Slots: {selected_slots}")

        return context


class NLSearchView(BaseCourseView):
    """UC-2: natural-language search implementation."""

    template_name = "courses/search_nl.html"

    def get_context_data(self, **kwargs):
        """
        Flow:
        1. Capture raw query 'q'
        2. Use MLService to adapt raw string into structured filters (Adapter Pattern)
        3. Build SearchContext with extracted parameters
        4. Execute search via SearchFacade using a chain of strategies (Strategy Pattern)
        """
        context = super().get_context_data(**kwargs)
        query = self.request.GET.get('q', '')

        # STEP 1: Get the domain student (Reused from BaseCourseView)
        student_domain_obj = self._get_student_domain()

        # STEP 3: Setup SearchContext
        # We merge the AI-parsed filters into the context extras
        search_context = SearchContext(
            student=student_domain_obj,
            extras={'query_string': query}
        )

        # STEP 4: Build Strategy Chain
        # We use a chain of strategies. Even though the ML has 'spotted' the values,
        # we let the specialized Filter classes handle the actual course matching.
        strategies = [
            NLQueryCommand(),
            ConflictFilter(),     # Always apply conflict check if student is logged in
            DepartmentFilter(),   # Handles '資工系', '通識'
            CreditsFilter(),      # Handles '3學分', '兩學分'
            RatingFilter(),       # Handles '評價4'
            TimeSlotGridFilter(),
            CategoryFilter()

        ]

        # STEP 5: Run the search
        facade = SearchFacade(strategies=strategies)
        all_course_records = CourseRecord.objects.all()
        all_courses = [course_record_to_domain(r) for r in all_course_records]

        results = facade.search(all_courses, search_context)

        # STEP 6: Prepare context for template
        context['query'] = query
        context['results_cards'] = [course_to_card_dict(c) for c in results]
        context['total_count'] = len(results)
        context['parsed_filters'] = search_context.extras

        # Re-include student data for the navbar/personalized UI
        context['student'] = student_domain_obj

        return context
