"""Group C views.

Owner: 蔡政翰
"""
from apps.core.views import MobileAwareView


class DashboardView(MobileAwareView):  # UC-6
    template_name = "graduation/dashboard.html"


class FeasibilityView(MobileAwareView):  # UC-7
    template_name = "graduation/feasibility.html"


class ProgramsView(MobileAwareView):  # UC-8
    template_name = "graduation/programs.html"


class CreditTransferView(MobileAwareView):  # supporting
    template_name = "graduation/credit_transfer.html"
