"""Group A views — UC-1 course search, UC-2 natural-language search.

Owner: 呂益鈞
"""
import json

from django.core.serializers.json import DjangoJSONEncoder
from django.db.models import Count, Q

from apps.core.models import CourseRecord, StudentCourseEnrollmentRecord, StudentRecord
from apps.core.services import course_record_to_domain, school_period_map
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

# Grid label → ``TimeSlot.period`` integer mapping.
#
# The mapping is school-specific: NTNU labels its periods "1"..."10"
# then "A"..."E" (1..15 integer), while other schools may number 1..14
# or use different codes. We treat the NTNU sequence below as the
# default in-memory layout because the UC-1 grid template is currently
# rendered for the NTNU schedule. ``_period_to_int_for(school)`` looks
# up the canonical ``period_code → period_int`` map from
# ``SchoolPeriodSchedule`` so adding another school does not require
# editing this file.
#
# Earlier revisions had ``"0"`` at index 0 plus a ``+1`` offset, which
# accidentally shifted the whole grid by one (a user clicking period 3
# filtered for period 4). The current layout matches both the JS grid
# in ``static/js/timeslot-grid.js`` and the seed-data integer literally.
NTNU_DEFAULT_PERIODS: tuple[str, ...] = (
    "1", "2", "3", "4", "5", "6", "7", "8", "9", "10",
    "A", "B", "C", "D", "E",
)
# Kept as a module-level alias for legacy NTNU-only callers; new code
# should call ``_period_to_int_for(school, campus)`` so multi-school
# deployments resolve correctly.
ALL_PERIODS: tuple[str, ...] = NTNU_DEFAULT_PERIODS
PERIOD_TO_INT: dict[str, int] = {
    code: i + 1 for i, code in enumerate(NTNU_DEFAULT_PERIODS)
}


def _period_to_int_for(school: str, campus: str = "") -> dict[str, int]:
    """Return ``{period_code: 1-based int}`` for one (school, campus).

    Pulls live rows from ``SchoolPeriodSchedule`` so a new school only
    needs ``setup_schedules`` to be runnable. Falls back to the NTNU
    layout if the schedule is missing so a fresh dev DB still serves
    the grid.
    """
    schedule = school_period_map(school, campus)
    if not schedule:
        return dict(PERIOD_TO_INT)
    ordered = sorted(schedule.items(), key=lambda kv: kv[1][0])
    return {code: idx + 1 for idx, (code, _) in enumerate(ordered)}


def _viewer_school(request) -> str:
    """Best-effort look-up of the requester's home school.

    Returns ``"ntnu"`` for anonymous users or accounts without a
    matching ``StudentRecord`` — both fall back to the NTNU grid that
    the search template currently renders.
    """
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return "ntnu"
    try:
        return StudentRecord.objects.values_list("school", flat=True).get(
            student_id=user.username,
        ) or "ntnu"
    except StudentRecord.DoesNotExist:
        return "ntnu"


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


def _rating_color(rating: float) -> str:
    if rating >= 4:
        return 'var(--success-500)'
    if rating >= 3:
        return 'var(--accent-500)'
    return 'var(--danger-500)'


def course_to_card_dict(course, *, capacity: int = 0, enrolled: int = 0) -> dict:
    """Convert domain Course to card display format for search results.

    Args:
        course: Domain course object.
        capacity: Course capacity from CourseRecord. 0 means unknown.
        enrolled: Live enrollment count (PLANNED + ENROLLED rows). 0 means
            no current registrations.

    Returns:
        Dictionary with all fields needed for template rendering.
    """
    day_map = {1: '一', 2: '二', 3: '三', 4: '四', 5: '五', 6: '六', 7: '日'}
    slots_display = ', '.join(
        f"週{day_map.get(slot.day, slot.day)} {slot.period}節"
        for slot in course.timeslots
    )

    grade_dist = course.get_grade_dist()
    a_plus_pct = int(grade_dist.a_plus_pct) if grade_dist else 0

    # NOTE: get_avg_rating() returns 0.0 until Group E wires in a real rating
    # service; the three breakdown columns will show identical values for now.
    rating_teach = course.get_avg_rating()
    rating_content = course.get_avg_rating()
    rating_grade = course.get_avg_rating()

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
        'enrolled': enrolled,
        'capacity': capacity,
        'rating_teach': rating_teach,
        'rating_content': rating_content,
        'rating_grade': rating_grade,
        'rating_teach_pct': rating_teach_pct,
        'rating_content_pct': rating_content_pct,
        'rating_grade_pct': rating_grade_pct,
        'rating_teach_color': _rating_color(rating_teach),
        'rating_content_color': _rating_color(rating_content),
        'rating_grade_color': _rating_color(rating_grade),
    }


def _annotated_courses_with_stats():
    """Return all CourseRecords with live enrollment count annotated.

    Builds a {code: {capacity, enrolled}} dict alongside the domain course
    list so cards can show real numbers instead of placeholders.
    """
    records = (
        CourseRecord.objects
        .select_related("teacher")
        .annotate(
            live_enrolled=Count(
                "enrollments",
                filter=Q(enrollments__status__in=[
                    StudentCourseEnrollmentRecord.Status.PLANNED,
                    StudentCourseEnrollmentRecord.Status.ENROLLED,
                ]),
            ),
        )
    )
    domain_courses = [course_record_to_domain(r) for r in records]
    stats = {
        r.code: {"capacity": r.capacity, "enrolled": r.live_enrolled}
        for r in records
    }
    return domain_courses, stats


class HomeView(MobileAwareView):
    """P0 home / dashboard."""
    template_name = "courses/home.html"


class BaseCourseView(MobileAwareView):
    """Shared logic between UC-1 SearchView and UC-2 NLSearchView."""

    def _get_student_domain(self) -> Student | None:
        """Hydrate the logged-in student into a domain object with enrollments.

        Returns None if there is no authenticated user or no matching
        ``StudentRecord``. Pulls PLANNED + ENROLLED courses so conflict
        checks cover both confirmed and draft picks.
        """
        if not self.request.user.is_authenticated:
            return None

        try:
            student_record = StudentRecord.objects.get(
                student_id=self.request.user.username,
            )
        except StudentRecord.DoesNotExist:
            return None

        enrollments = (
            StudentCourseEnrollmentRecord.objects.filter(
                student=student_record,
                status__in=[
                    StudentCourseEnrollmentRecord.Status.PLANNED,
                    StudentCourseEnrollmentRecord.Status.ENROLLED,
                ],
            ).select_related("course__teacher")
        )
        enrolled_courses = [course_record_to_domain(e.course) for e in enrollments]
        return Student(
            student_id=student_record.student_id,
            name=student_record.name,
            department=student_record.department,
            grade=student_record.grade,
            enrolled_courses=enrolled_courses,
        )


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

        # STEP 1: Fetch all courses + per-course enrollment stats.
        all_courses, course_stats = _annotated_courses_with_stats()

        # STEP 2: Resolve the logged-in student into a domain object.
        student_domain_obj = self._get_student_domain()

        # STEP 3: Extract filter params from request.GET.
        min_rating = self.request.GET.get('min_rating')
        min_a_plus_pct = self.request.GET.get('min_a_plus_pct')
        selected_department = self.request.GET.get('department')
        selected_credits = self.request.GET.get('credits')
        max_workload = self.request.GET.get('max_workload')

        # Parse time slot grid selection from request (format: "1_3,2_5").
        selected_slots_str = self.request.GET.get('selected_slots', '')
        selected_slots = []

        # Build the period-code → period-int map for the viewer's
        # school. Resolved from the authenticated StudentRecord; anon
        # viewers and missing data both fall back to NTNU because the
        # grid template they see is the NTNU layout.
        viewer_school = _viewer_school(self.request)
        period_map = _period_to_int_for(viewer_school)

        if selected_slots_str:
            for slot_pair in selected_slots_str.split(','):
                if '_' in slot_pair:
                    try:
                        day_str, p_code = slot_pair.split('_')
                        day = int(day_str)

                        # Handle potential 0-indexed day from frontend (Sun=0..Sat=6)
                        # Back-end expects Mon=1..Sun=7, but we'll stick to logic
                        # in apps/courses/views.py which assumes day + 1.
                        period = period_map.get(p_code.upper())

                        if period:
                            selected_slots.append(
                                TimeSlot(
                                    day=day + 1,
                                    period=period,
                                    school=viewer_school,
                                    period_code=p_code.upper(),
                                )
                            )
                    except (ValueError, TypeError):
                        continue

        # STEP 4: Build strategies based on requested filters.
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

        # STEP 8: Pass results to template context.
        results_cards = [
            course_to_card_dict(course, **course_stats.get(course.code, {}))
            for course in results
        ]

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

        # STEP 5: Run the search.
        facade = SearchFacade(strategies=strategies)
        all_courses, course_stats = _annotated_courses_with_stats()
        results = facade.search(all_courses, search_context)

        # STEP 6: Prepare context for template.
        context['query'] = query
        context['results_cards'] = [
            course_to_card_dict(c, **course_stats.get(c.code, {})) for c in results
        ]
        context['total_count'] = len(results)
        context['parsed_filters'] = search_context.extras
        context['student'] = student_domain_obj

        return context
