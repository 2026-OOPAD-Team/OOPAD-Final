"""SearchFacade — entry point for course search.

Composes a list of FilterStrategy instances and applies them in order.
Empty strategy list is allowed (returns all courses).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from domain.search.filter_strategy import FilterStrategy, SearchContext

if TYPE_CHECKING:
    from domain.core.course import BaseCourse


@dataclass
class SearchFacade:
    """Apply a chain of filter strategies to a course list."""

    strategies: list[FilterStrategy]

    def search(
        self, courses: list[BaseCourse], context: SearchContext
    ) -> list[BaseCourse]:
        result = list(courses)
        for strategy in self.strategies:
            result = strategy.apply(result, context)
        return result
