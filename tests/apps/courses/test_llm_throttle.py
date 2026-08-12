"""Tests for the NL search LLM rate limiter.

The Anthropic API costs money on every call, so the dispatcher gates
each LLM hit through ``apps.courses.services.llm_throttle``. These
tests cover the per-IP cap, the global hourly cap, the global daily
cap, the cache TTL behaviour, and the post-call ``record`` step.
"""
from __future__ import annotations

import pytest
from django.core.cache import cache
from django.test import RequestFactory, override_settings

from apps.courses.services import llm_throttle


@pytest.fixture(autouse=True)
def _clear_cache():
    """Per-test cache reset so counters don't leak across tests."""
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def rf() -> RequestFactory:
    return RequestFactory()


def _request(rf: RequestFactory, ip: str = "1.2.3.4"):
    req = rf.get("/search/nl/?q=test")
    req.META["REMOTE_ADDR"] = ip
    return req


def test_first_call_is_allowed(rf):
    decision = llm_throttle.check(_request(rf))
    assert decision.allowed is True
    assert decision.reason == ""


def test_per_ip_limit_blocks_after_cap(rf, monkeypatch):
    monkeypatch.setenv("DJANGO_NL_LLM_PER_IP_HOURLY", "3")
    monkeypatch.setenv("DJANGO_NL_LLM_GLOBAL_HOURLY", "9999")
    monkeypatch.setenv("DJANGO_NL_LLM_GLOBAL_DAILY", "9999")

    req = _request(rf, ip="9.9.9.9")
    for _ in range(3):
        assert llm_throttle.check(req).allowed is True
        llm_throttle.record(req)

    decision = llm_throttle.check(req)
    assert decision.allowed is False
    assert decision.reason == "ip_hour"
    assert decision.used == 3
    assert decision.limit == 3


def test_different_ips_have_independent_quotas(rf, monkeypatch):
    monkeypatch.setenv("DJANGO_NL_LLM_PER_IP_HOURLY", "2")
    monkeypatch.setenv("DJANGO_NL_LLM_GLOBAL_HOURLY", "9999")
    monkeypatch.setenv("DJANGO_NL_LLM_GLOBAL_DAILY", "9999")

    req_a = _request(rf, ip="10.0.0.1")
    req_b = _request(rf, ip="10.0.0.2")

    for _ in range(2):
        llm_throttle.record(req_a)
    assert llm_throttle.check(req_a).allowed is False
    # B is still untouched.
    assert llm_throttle.check(req_b).allowed is True


def test_global_hourly_cap(rf, monkeypatch):
    monkeypatch.setenv("DJANGO_NL_LLM_PER_IP_HOURLY", "9999")
    monkeypatch.setenv("DJANGO_NL_LLM_GLOBAL_HOURLY", "5")
    monkeypatch.setenv("DJANGO_NL_LLM_GLOBAL_DAILY", "9999")

    for i in range(5):
        req = _request(rf, ip=f"172.16.0.{i}")
        llm_throttle.record(req)

    # Sixth call from a fresh IP still hits the global cap.
    decision = llm_throttle.check(_request(rf, ip="172.16.0.99"))
    assert decision.allowed is False
    assert decision.reason == "global_hour"


def test_global_daily_cap(rf, monkeypatch):
    monkeypatch.setenv("DJANGO_NL_LLM_PER_IP_HOURLY", "9999")
    monkeypatch.setenv("DJANGO_NL_LLM_GLOBAL_HOURLY", "9999")
    monkeypatch.setenv("DJANGO_NL_LLM_GLOBAL_DAILY", "3")

    for i in range(3):
        llm_throttle.record(_request(rf, ip=f"192.168.1.{i}"))

    decision = llm_throttle.check(_request(rf, ip="192.168.2.1"))
    assert decision.allowed is False
    assert decision.reason == "global_day"


@override_settings(TRUSTED_PROXY_IPS=["10.0.0.9"])
def test_cf_connecting_ip_is_trusted_over_remote_addr(rf):
    """The operator declared 10.0.0.9 a proxy, so its header is believed."""
    req = rf.get("/search/nl/?q=test")
    req.META["REMOTE_ADDR"] = "10.0.0.9"
    req.META["HTTP_CF_CONNECTING_IP"] = "203.0.113.5"
    assert llm_throttle.get_client_ip(req) == "203.0.113.5"


@override_settings(TRUSTED_PROXY_IPS=["10.0.0.0/24"])
def test_trusted_proxy_accepts_cidr_ranges(rf):
    """Cloudflare publishes ranges, not single addresses."""
    req = rf.get("/search/nl/?q=test")
    req.META["REMOTE_ADDR"] = "10.0.0.42"
    req.META["HTTP_CF_CONNECTING_IP"] = "203.0.113.5"
    assert llm_throttle.get_client_ip(req) == "203.0.113.5"


@override_settings(TRUSTED_PROXY_IPS=["172.16.0.1"])
def test_cf_header_ignored_from_an_undeclared_peer(rf):
    """A trusted-proxy list that doesn't cover the peer still rejects."""
    req = rf.get("/search/nl/?q=test")
    req.META["REMOTE_ADDR"] = "10.0.0.9"
    req.META["HTTP_CF_CONNECTING_IP"] = "203.0.113.5"
    assert llm_throttle.get_client_ip(req) == "10.0.0.9"


def test_cf_connecting_ip_ignored_when_no_trusted_proxy_configured(rf):
    """Default deployment declares no proxy, so the header is just a
    client-supplied string and must not become the quota key."""
    req = rf.get("/search/nl/?q=test")
    req.META["REMOTE_ADDR"] = "10.0.0.9"
    req.META["HTTP_CF_CONNECTING_IP"] = "203.0.113.5"
    assert llm_throttle.get_client_ip(req) == "10.0.0.9"


def test_rotating_cf_header_cannot_mint_fresh_quota_buckets(rf, monkeypatch):
    """One client rotating CF-Connecting-IP must stay inside one bucket."""
    monkeypatch.setenv("DJANGO_NL_LLM_PER_IP_HOURLY", "2")
    monkeypatch.setenv("DJANGO_NL_LLM_GLOBAL_HOURLY", "9999")
    monkeypatch.setenv("DJANGO_NL_LLM_GLOBAL_DAILY", "9999")

    def spoofed(value: str):
        req = rf.get("/search/nl/?q=test")
        req.META["REMOTE_ADDR"] = "10.0.0.9"
        req.META["HTTP_CF_CONNECTING_IP"] = value
        return req

    for value in ("1.1.1.1", "2.2.2.2"):
        req = spoofed(value)
        assert llm_throttle.check(req).allowed is True
        llm_throttle.record(req)

    decision = llm_throttle.check(spoofed("3.3.3.3"))
    assert decision.allowed is False
    assert decision.reason == "ip_hour"


def test_spoofable_x_forwarded_for_is_ignored(rf):
    """Leftmost X-Forwarded-For is client-controlled; it must NOT be
    used as the rate-limit key or the per-IP cap is trivially bypassed."""
    req = rf.get("/search/nl/?q=test")
    req.META["REMOTE_ADDR"] = "10.0.0.9"
    req.META["HTTP_X_FORWARDED_FOR"] = "1.2.3.4, 5.6.7.8"
    # No CF header → falls back to REMOTE_ADDR, ignoring the spoofable XFF.
    assert llm_throttle.get_client_ip(req) == "10.0.0.9"


def test_falls_back_to_remote_addr_without_cf_header(rf):
    req = rf.get("/search/nl/?q=test")
    req.META["REMOTE_ADDR"] = "198.51.100.2"
    assert llm_throttle.get_client_ip(req) == "198.51.100.2"


def test_record_increments_all_three_counters(rf):
    req = _request(rf, ip="198.51.100.7")
    snapshot_before = llm_throttle.snapshot(req)
    assert snapshot_before["ip_hourly"] == 0
    assert snapshot_before["global_hourly"] == 0
    assert snapshot_before["global_daily"] == 0

    llm_throttle.record(req)

    snapshot_after = llm_throttle.snapshot(req)
    assert snapshot_after["ip_hourly"] == 1
    assert snapshot_after["global_hourly"] == 1
    assert snapshot_after["global_daily"] == 1


def test_check_does_not_mutate(rf, monkeypatch):
    monkeypatch.setenv("DJANGO_NL_LLM_PER_IP_HOURLY", "5")
    req = _request(rf, ip="203.0.113.8")
    for _ in range(5):
        llm_throttle.check(req)
    # All checks observed the same zero-count snapshot.
    snap = llm_throttle.snapshot(req)
    assert snap["ip_hourly"] == 0


def test_env_int_falls_back_to_default(monkeypatch):
    monkeypatch.setenv("DJANGO_NL_LLM_PER_IP_HOURLY", "")
    assert llm_throttle._env_int("DJANGO_NL_LLM_PER_IP_HOURLY", 30) == 30
    monkeypatch.setenv("DJANGO_NL_LLM_PER_IP_HOURLY", "not_a_number")
    assert llm_throttle._env_int("DJANGO_NL_LLM_PER_IP_HOURLY", 30) == 30
    monkeypatch.delenv("DJANGO_NL_LLM_PER_IP_HOURLY", raising=False)
    assert llm_throttle._env_int("DJANGO_NL_LLM_PER_IP_HOURLY", 30) == 30
