from django.urls import path

from apps.graduation import views

app_name = "graduation"

urlpatterns = [
    path("", views.DashboardView.as_view(), name="dashboard"),
    path("feasibility/", views.FeasibilityView.as_view(), name="feasibility"),
    path("programs/", views.ProgramsView.as_view(), name="programs"),
    path("credit-transfer/", views.CreditTransferView.as_view(), name="credit-transfer"),
]
