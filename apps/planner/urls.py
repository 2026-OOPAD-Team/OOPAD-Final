from django.urls import path

from apps.planner import views

app_name = "planner"

urlpatterns = [
    path("", views.PlannerView.as_view(), name="planner"),
    path("compare/", views.CompareView.as_view(), name="compare"),
    path("<str:version_id>/edit/", views.EditView.as_view(), name="edit"),
    path(
        "<str:version_id>/apply/",
        views.ApplyVersionView.as_view(),
        name="apply",
    ),
    path("future/", views.FuturePlannerView.as_view(), name="future"),
    path(
        "future/save/",
        views.FuturePlanSaveView.as_view(),
        name="future-save",
    ),
    path(
        "future/search/",
        views.FutureCourseSearchView.as_view(),
        name="future-search",
    ),
    path(
        "versions/save/",
        views.VersionSaveView.as_view(),
        name="version-save",
    ),
    path("empty-slots/", views.EmptySlotsView.as_view(), name="empty-slots"),
    path("simulate/", views.SimulateView.as_view(), name="simulate"),
    path("<str:version_id>/email/", views.EmailView.as_view(), name="email"),
    path("my/", views.MySchedulesView.as_view(), name="my-schedules"),
    path("batch-add/", views.BatchAddView.as_view(), name="batch-add"),
    path("enroll/", views.EnrollView.as_view(), name="enroll"),
    path("drop/", views.DropView.as_view(), name="drop"),
    path(
        "candidates/add/",
        views.CandidateAddView.as_view(),
        name="candidate-add",
    ),
    path(
        "candidates/batch-add/",
        views.CandidateBatchAddView.as_view(),
        name="candidate-batch-add",
    ),
    path(
        "candidates/remove/",
        views.CandidateRemoveView.as_view(),
        name="candidate-remove",
    ),
    path(
        "candidates/group/create/",
        views.CandidateGroupCreateView.as_view(),
        name="candidate-group-create",
    ),
    path(
        "candidates/group/rename/",
        views.CandidateGroupRenameView.as_view(),
        name="candidate-group-rename",
    ),
    path(
        "candidates/group/delete/",
        views.CandidateGroupDeleteView.as_view(),
        name="candidate-group-delete",
    ),
    path(
        "candidates/group/move/",
        views.CandidateGroupMoveView.as_view(),
        name="candidate-group-move",
    ),
    path("records/", views.RecordsView.as_view(), name="records"),
    path("conflict/", views.ConflictResolverView.as_view(), name="conflict"),
]
