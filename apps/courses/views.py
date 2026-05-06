"""Group A views — UC-1, UC-2.

Owner: 呂益鈞
Stub views — to be filled.
"""
import json

from django.core.serializers.json import DjangoJSONEncoder
from django.views.generic import TemplateView

from apps.core.models import CourseRecord, StudentRecord
from apps.core.services import course_record_to_domain, student_record_to_domain
from apps.core.views import MobileAwareView
from domain.core.timeslot import TimeSlot
from domain.search.filter_strategy import (
    ConflictFilter,
    GradeDistFilter,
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


class HomeView(MobileAwareView):
    """P0 home / dashboard."""
    template_name = "courses/home.html"


class SearchView(MobileAwareView):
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

        # STEP 2: Get the logged-in student (if exists)
        # Convert StudentRecord to domain Student object
        student_domain_obj = None
        if self.request.user.is_authenticated:
            try:
                student_record = StudentRecord.objects.get(student_id=self.request.user.username)
                student_domain_obj = student_record_to_domain(student_record)
            except StudentRecord.DoesNotExist:
                student_domain_obj = None

        # TODO: Remove debug prints after verification
        # print(f"DEBUG: student_domain_obj = {student_domain_obj}")
        # if student_domain_obj:
        #     print(f"DEBUG: enrolled_courses count = {len(student_domain_obj.enrolled_courses)}")

        # STEP 3: Extract filter params from request.GET
        min_rating = self.request.GET.get('min_rating')
        min_a_plus_pct = self.request.GET.get('min_a_plus_pct')

        # Parse time slot grid selection from request (format: "1_3,2_5")
        selected_slots_str = self.request.GET.get('selected_slots', '')
        selected_slots = []
        if selected_slots_str:
            for slot_pair in selected_slots_str.split(','):
                if slot_pair:
                    day, period = map(int, slot_pair.split('_'))
                    selected_slots.append(TimeSlot(day=day, period=period))

        # STEP 4: Build strategies based on requested filters
        strategies = []

        if self.request.GET.get('no_conflict'):
            strategies.append(ConflictFilter())

        if selected_slots:
            strategies.append(TimeSlotGridFilter())

        if min_rating:
            strategies.append(RatingFilter())

        if min_a_plus_pct:
            strategies.append(GradeDistFilter())

        # STEP 5: Build extras dict for SearchContext
        extras = {
            'selected_slots': selected_slots,
            'min_rating': float(min_rating) if min_rating else None,
            'min_a_plus_pct': float(min_a_plus_pct) if min_a_plus_pct else None,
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
        context['results'] = results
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
        return context


class NLSearchView(MobileAwareView):
    """UC-2: natural-language search."""

    template_name = "courses/search_nl.html"

    def get_context_data(self, **kwargs):
        """Natural language search — to be implemented.

        TODO: UC-2 Implementation
        - Parse natural language query from request.GET.get('q')
        - Use NLQueryFilter to extract filter parameters
        - Run SearchView logic with extracted filters
        - Return context with results and original query
        """
        context = super().get_context_data(**kwargs)
        # TODO: Implement UC-2 NL search
        return context
