"""Shared pytest fixtures.

Domain fixtures live in tests/domain/conftest.py (no Django).
Django fixtures live in tests/apps/conftest.py.
"""
from __future__ import annotations

import pytest
from django.core.cache import cache


@pytest.fixture(autouse=True)
def _clear_default_cache():
    """Reset the process-wide default cache around every test.

    The search-stats cache (apps.courses.views._annotated_courses_with_stats)
    and the llm_throttle counters both live in Django's default cache, which
    is a single LocMemCache instance shared across the whole test process.
    Without a reset, a stats blob cached by one test could be served to
    another test whose fixtures happen to produce the same data fingerprint,
    leaking wrong course / rating data across tests. Clearing before and
    after each test keeps them isolated; clearing an already-empty cache
    (e.g. in pure-domain tests) is a harmless no-op.
    """
    cache.clear()
    yield
    cache.clear()
