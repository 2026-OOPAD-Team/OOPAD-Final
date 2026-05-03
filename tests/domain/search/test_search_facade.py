"""Tests for SearchFacade — the entry point that chains strategies."""
from domain.search.filter_strategy import FilterStrategy, SearchContext
from domain.search.search_facade import SearchFacade


class _AcceptAll(FilterStrategy):
    def apply(self, courses, context):
        return list(courses)


class _RejectAll(FilterStrategy):
    def apply(self, courses, context):
        return []


def test_no_strategies_returns_all_courses() -> None:
    facade = SearchFacade(strategies=[])
    out = facade.search(courses=[1, 2, 3], context=SearchContext(student=None))
    assert out == [1, 2, 3]


def test_strategies_compose_in_order() -> None:
    facade = SearchFacade(strategies=[_AcceptAll(), _RejectAll()])
    out = facade.search(courses=[1, 2], context=SearchContext(student=None))
    assert out == []
