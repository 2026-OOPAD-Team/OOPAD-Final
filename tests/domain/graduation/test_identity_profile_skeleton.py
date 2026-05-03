"""Skeleton tests for IdentityProfile ABC."""
import pytest

from domain.graduation.identity_profile import IdentityProfile


def test_identity_profile_is_abstract() -> None:
    with pytest.raises(TypeError):
        IdentityProfile()  # type: ignore[abstract]
