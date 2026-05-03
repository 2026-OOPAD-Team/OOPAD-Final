"""Contract tests for FilterStrategy ABC."""
import pytest

from domain.search.filter_strategy import FilterStrategy, SearchContext


def test_filter_strategy_is_abstract() -> None:
    with pytest.raises(TypeError):
        FilterStrategy()  # type: ignore[abstract]


def test_concrete_strategy_must_implement_apply() -> None:
    class _Bad(FilterStrategy):
        pass

    with pytest.raises(TypeError):
        _Bad()  # type: ignore[abstract]


def test_search_context_carries_student_and_extras() -> None:
    ctx = SearchContext(student=None, extras={"max_credits": 18})
    assert ctx.extras["max_credits"] == 18
