from django.urls import path

from apps.graduation import views

app_name = "graduation"

urlpatterns = [
    path("", views.DashboardView.as_view(), name="dashboard"),
    path("feasibility/", views.FeasibilityView.as_view(), name="feasibility"),
    path("programs/", views.ProgramsView.as_view(), name="programs"),
    path("identities/join/", views.IdentityJoinView.as_view(), name="identity-join"),
    path("identities/leave/", views.IdentityLeaveView.as_view(), name="identity-leave"),
    path("credit-transfer/", views.CreditTransferView.as_view(), name="credit-transfer"),
]
