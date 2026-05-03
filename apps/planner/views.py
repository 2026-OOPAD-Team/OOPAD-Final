"""Group B+D+F views.

Owner: 黃以謙 + 張呈義
"""
from apps.core.views import MobileAwareView


class PlannerView(MobileAwareView):  # UC-3
    template_name = "planner/planner.html"


class CompareView(MobileAwareView):  # UC-4
    template_name = "planner/compare.html"


class EditView(MobileAwareView):  # UC-5
    template_name = "planner/edit.html"


class FourYearView(MobileAwareView):  # UC-9
    template_name = "planner/four_year.html"


class EmptySlotsView(MobileAwareView):  # UC-10
    template_name = "planner/empty_slots.html"


class SimulateView(MobileAwareView):  # UC-14
    template_name = "planner/simulate.html"


class EmailView(MobileAwareView):  # UC-15
    template_name = "planner/email.html"


class MySchedulesView(MobileAwareView):  # supporting
    template_name = "planner/my_schedules.html"


class BatchAddView(MobileAwareView):  # supporting
    template_name = "planner/batch_add.html"


class ConflictResolverView(MobileAwareView):  # supporting
    template_name = "planner/conflict_resolver.html"
