"""F01 admin backdoor removal: the seed command must not ship a
publicly-known superuser password.

Before this fix ``seed_data`` created an ``admin`` superuser whose
password was the hardcoded, source-visible ``demo1234`` and re-asserted
that password on every deploy (``check_password`` mismatch → reset),
which also silently reverted any manual password change. The fixed
behaviour:

  - No ``DJANGO_ADMIN_PASSWORD`` env var → the admin account exists but
    has an unusable password (nobody can log in through the backdoor).
  - ``DJANGO_ADMIN_PASSWORD`` set → the password is applied only when the
    account is newly created; a later manual change survives re-seeding.
"""
from __future__ import annotations

import io

import pytest
from django.contrib.auth.models import User
from django.core.management import call_command

pytestmark = pytest.mark.django_db


def _run_seed() -> None:
    call_command("seed_data", stdout=io.StringIO(), stderr=io.StringIO())


def test_admin_has_no_usable_password_without_env(monkeypatch) -> None:
    monkeypatch.delenv("DJANGO_ADMIN_PASSWORD", raising=False)
    _run_seed()
    admin = User.objects.get(username="admin")
    # The account may still exist for the 系統管理員 actor, but must not be
    # loginable via any known credential.
    assert not admin.has_usable_password()
    assert not admin.check_password("demo1234")
    # No superuser anywhere may carry a usable password in this state.
    for su in User.objects.filter(is_superuser=True):
        assert not su.has_usable_password()


def test_seed_warns_on_stderr_when_admin_password_missing(monkeypatch) -> None:
    monkeypatch.delenv("DJANGO_ADMIN_PASSWORD", raising=False)
    err = io.StringIO()
    call_command("seed_data", stdout=io.StringIO(), stderr=err)
    assert "DJANGO_ADMIN_PASSWORD" in err.getvalue()


def test_admin_uses_env_password_when_set(monkeypatch) -> None:
    monkeypatch.setenv("DJANGO_ADMIN_PASSWORD", "s3cret-admin-pw")
    _run_seed()
    admin = User.objects.get(username="admin")
    assert admin.is_superuser
    assert admin.check_password("s3cret-admin-pw")


def test_env_password_does_not_overwrite_manual_change_on_reseed(monkeypatch) -> None:
    monkeypatch.setenv("DJANGO_ADMIN_PASSWORD", "s3cret-admin-pw")
    _run_seed()
    # Administrator rotates the password by hand after first deploy.
    admin = User.objects.get(username="admin")
    admin.set_password("rotated-by-hand")
    admin.save(update_fields=["password"])
    # A subsequent deploy re-runs the seed; the manual password must hold.
    _run_seed()
    admin = User.objects.get(username="admin")
    assert admin.check_password("rotated-by-hand")
    assert not admin.check_password("s3cret-admin-pw")


def test_reseed_replaces_preexisting_public_demo_password_on_admin(monkeypatch) -> None:
    """A site previously seeded with the hardcoded ``demo1234`` superuser
    must lose that backdoor once ``DJANGO_ADMIN_PASSWORD`` is configured.

    This reproduces the accepted blocker: the old seed shipped
    ``admin`` / ``demo1234``. On the fixed seed, an operator sets
    ``DJANGO_ADMIN_PASSWORD`` and re-runs. Because the account already
    exists (``admin_new`` is False), a naive "set only on first create"
    branch would leave the publicly-known ``demo1234`` valid and ignore
    the new password. The fix must overwrite the known-public credential.
    """
    # Simulate the legacy deploy: an existing admin superuser whose
    # password is the source-visible demo value.
    admin = User.objects.create(
        username="admin",
        email="admin@ntnu.edu.tw",
        first_name="系統管理員",
        is_active=True,
        is_staff=True,
        is_superuser=True,
    )
    admin.set_password("demo1234")
    admin.save(update_fields=["password"])

    monkeypatch.setenv("DJANGO_ADMIN_PASSWORD", "newsecret-9821")
    _run_seed()

    admin = User.objects.get(username="admin")
    assert not admin.check_password("demo1234")
    assert admin.check_password("newsecret-9821")


def test_seed_stdout_never_prints_a_plaintext_password(monkeypatch) -> None:
    monkeypatch.setenv("DJANGO_ADMIN_PASSWORD", "s3cret-admin-pw")
    out = io.StringIO()
    call_command("seed_data", stdout=out, stderr=io.StringIO())
    printed = out.getvalue()
    assert "s3cret-admin-pw" not in printed
    assert "demo1234" not in printed
