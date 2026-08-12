"""CreditsFilter must degrade on malformed input instead of raising (P23).

``extras['credits']`` arrives straight off the ``/search/`` query string
— SearchView appends the strategy for any non-empty value — so a
hand-typed ``?credits=abc`` reached ``int()`` unguarded and surfaced as
a 500. Every sibling filter in ``domain.search.filter_strategy``
(PeriodRangeFilter, PeriodStartFilter, MinRatingFilter,
GradingSweetnessFilter) already swallows the conversion error and
passes the courses through; these tests pin the same contract here.
"""
from __future__ import annotations

import pytest

from domain.search.filter_strategy import CreditsFilter, SearchContext


@pytest.mark.parametrize(
    "bad_value",
    ["abc", "3.0", "3;drop", " ", "1e3", "", "3,4"],
)
def test_malformed_credits_passes_everything_through(
    bad_value, course_mon3, course_tue5,
):
    """A non-integer string is ignored, not raised."""
    f = CreditsFilter()
    context = SearchContext(student=None, extras={"credits": bad_value})

    result = f.apply([course_mon3, course_tue5], context)
    assert result == [course_mon3, course_tue5]


def test_valid_string_credits_still_filters(course_mon3, course_tue5):
    """The happy path is unchanged: "3" keeps only the 3-credit course."""
    f = CreditsFilter()
    context = SearchContext(student=None, extras={"credits": "3"})

    result = f.apply([course_mon3, course_tue5], context)
    assert result == [course_mon3]


def test_integer_credits_still_filters(course_mon3, course_tue5):
    """The NL path passes a real int (ParsedQuery.credits); still works."""
    f = CreditsFilter()
    context = SearchContext(student=None, extras={"credits": 2})

    result = f.apply([course_mon3, course_tue5], context)
    assert result == [course_tue5]
