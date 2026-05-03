from django.urls import path

from apps.courses import views

app_name = "courses"

urlpatterns = [
    path("", views.HomeView.as_view(), name="home"),
    path("search/", views.SearchView.as_view(), name="search"),
    path("search/nl/", views.NLSearchView.as_view(), name="search-nl"),
]
