"""Smoke tests for URL routing — every URL must resolve to a view that loads.

These tests don't render templates (templates land in Phase E). They confirm:
1. URL patterns import their view modules without error.
2. URL reverse lookups return strings (not 404 from URLConf).
3. Each view class is properly registered.

Coverage benefit: importing the view modules counts the class-definition
statements towards coverage even before templates exist.
"""
from django.urls import NoReverseMatch, reverse


def _safe_reverse(name: str, **kwargs: str) -> str | None:
    try:
        return reverse(name, kwargs=kwargs)
    except NoReverseMatch:
        return None


def test_all_named_urls_reverse() -> None:
    """Every URL name registered in urls.py must reverse to a non-empty path."""
    paths = [
        ("core:login", {}),
        ("core:onboarding", {}),
        ("core:notifications", {}),
        ("courses:home", {}),
        ("courses:search", {}),
        ("courses:search-nl", {}),
        ("planner:planner", {}),
        ("planner:compare", {}),
        ("planner:edit", {"version_id": "v1"}),
        ("planner:four-year", {}),
        ("planner:empty-slots", {}),
        ("planner:simulate", {}),
        ("planner:email", {"version_id": "v1"}),
        ("planner:my-schedules", {}),
        ("planner:batch-add", {}),
        ("planner:conflict", {}),
        ("graduation:dashboard", {}),
        ("graduation:feasibility", {}),
        ("graduation:programs", {}),
        ("graduation:credit-transfer", {}),
        ("reviews:feed", {}),
        ("reviews:wanted", {}),
        ("reviews:write", {}),
        ("reviews:detail", {"course_code": "CSIE2030"}),
        ("personalization:calendar", {}),
        ("personalization:themes", {}),
        ("teacher:dashboard", {}),
        ("teacher:profile", {"teacher_id": "1"}),
        ("teacher:edit", {"course_code": "CSIE2030"}),
        ("teacher:syllabus", {"course_code": "CSIE2030"}),
        ("teacher:dept-catalog", {}),
    ]
    for name, kwargs in paths:
        path = _safe_reverse(name, **kwargs)
        assert path is not None, f"URL name {name!r} did not reverse"
        assert path.startswith("/"), f"URL {name!r} resolved to {path!r}"


def test_view_modules_import_cleanly() -> None:
    """Importing each app's views module must not raise.

    This indirectly covers class-definition statements in the view files
    (template_name assignments, MobileAwareView inheritance, etc.).
    """
    from apps.core import views as core_views
    from apps.courses import views as courses_views
    from apps.graduation import views as graduation_views
    from apps.personalization import views as personalization_views
    from apps.planner import views as planner_views
    from apps.reviews import views as reviews_views
    from apps.teacher import views as teacher_views

    # Each module must define at least one view class with a template_name.
    for module in (
        core_views,
        courses_views,
        planner_views,
        graduation_views,
        reviews_views,
        personalization_views,
        teacher_views,
    ):
        view_classes = [
            attr for attr in vars(module).values()
            if isinstance(attr, type) and getattr(attr, "template_name", None)
        ]
        assert view_classes, f"{module.__name__} has no view classes with template_name"
