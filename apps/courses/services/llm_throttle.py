"""Cache-backed rate limiter for the NL search LLM fallback.

The Anthropic API is metered and the demo deployment has no payment
ceiling, so we gate the LLM path with a small bucket:

- per-IP hourly cap so a single client can't drain the budget by
  spamming `/search/nl/`
- global hourly + daily caps so the total spend is bounded regardless
  of how many distinct clients hit us

When any cap is exceeded, the dispatcher falls back to the rule path
transparently (the LLM call raises, the dispatcher catches and uses
the rule result — the user still gets answers, just from regex/jieba
instead of Claude).

All quotas are env-driven so we can bump them at runtime without a
redeploy:

- DJANGO_NL_LLM_PER_IP_HOURLY (default 30)
- DJANGO_NL_LLM_GLOBAL_HOURLY (default 500)
- DJANGO_NL_LLM_GLOBAL_DAILY  (default 2000)

Backend note: uses Django's default cache. Railway's Hobby plan runs a
single instance so LocMemCache is fine.  Multi-instance deployments
should configure Redis (or any shared cache); the API surface here
doesn't change.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import UTC, datetime

from django.core.cache import cache


def _hour_bucket() -> str:
    return datetime.now(tz=UTC).strftime("%Y%m%d%H")


def _day_bucket() -> str:
    return datetime.now(tz=UTC).strftime("%Y%m%d")


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass(frozen=True)
class ThrottleDecision:
    """Outcome of a single ``check`` call."""

    allowed: bool
    reason: str = ""  # "" / "ip_hour" / "global_hour" / "global_day"
    # The numeric limit that the failing counter was up against, so the
    # caller can show "已用 30 / 30 次" to the user.
    limit: int = 0
    used: int = 0


def get_client_ip(request) -> str:
    """Trusted client IP behind Cloudflare / Railway.

    The naive "leftmost X-Forwarded-For entry" is the ORIGINAL client
    only when no hop in the chain is hostile — but that leftmost value
    is fully attacker-controlled (a client can send any
    ``X-Forwarded-For`` it likes), so keying the per-IP rate-limit on it
    lets one client rotate the header and defeat the cap entirely.

    Cloudflare sits in front of this deployment and sets
    ``CF-Connecting-IP`` to the real client address, overwriting any
    client-supplied value, so we trust that first. When it's absent
    (local dev, or a request that didn't transit Cloudflare) we fall
    back to ``REMOTE_ADDR`` — behind a proxy that collapses every
    client to the proxy's own address, which makes the per-IP cap
    behave like a stricter shared cap rather than something bypassable.
    The spoofable leftmost-XFF path is deliberately NOT used.
    """
    cf_ip = request.META.get("HTTP_CF_CONNECTING_IP", "").strip()
    if cf_ip:
        return cf_ip
    return request.META.get("REMOTE_ADDR", "") or "unknown"


def check(request) -> ThrottleDecision:
    """Inspect the current counters; do NOT mutate them.

    Call this BEFORE issuing the LLM request. If ``allowed`` is False,
    skip the LLM and use whatever the rule parser produced. If True,
    proceed and ``record()`` after the API call returns.
    """
    ip = get_client_ip(request)
    hour = _hour_bucket()
    day = _day_bucket()

    ip_hourly_limit = _env_int("DJANGO_NL_LLM_PER_IP_HOURLY", 30)
    global_hourly_limit = _env_int("DJANGO_NL_LLM_GLOBAL_HOURLY", 500)
    global_daily_limit = _env_int("DJANGO_NL_LLM_GLOBAL_DAILY", 2000)

    ip_count = cache.get(f"llm:ip:{ip}:{hour}", 0) or 0
    global_hour_count = cache.get(f"llm:global:hour:{hour}", 0) or 0
    global_day_count = cache.get(f"llm:global:day:{day}", 0) or 0

    if ip_count >= ip_hourly_limit:
        return ThrottleDecision(
            allowed=False, reason="ip_hour",
            limit=ip_hourly_limit, used=ip_count,
        )
    if global_hour_count >= global_hourly_limit:
        return ThrottleDecision(
            allowed=False, reason="global_hour",
            limit=global_hourly_limit, used=global_hour_count,
        )
    if global_day_count >= global_daily_limit:
        return ThrottleDecision(
            allowed=False, reason="global_day",
            limit=global_daily_limit, used=global_day_count,
        )
    return ThrottleDecision(allowed=True)


def record(request) -> None:
    """Increment counters after a successful LLM call.

    Should only be called when the LLM request actually completed. A
    raised exception during the API call leaves the counters at their
    previous value so a transient failure doesn't burn quota.
    """
    ip = get_client_ip(request)
    hour = _hour_bucket()
    day = _day_bucket()
    _incr(f"llm:ip:{ip}:{hour}", ttl=3600)
    _incr(f"llm:global:hour:{hour}", ttl=3600)
    _incr(f"llm:global:day:{day}", ttl=86400)


def _incr(key: str, ttl: int) -> None:
    """Atomic-ish increment with TTL bootstrap.

    ``cache.incr`` requires the key to already exist; on miss we
    ``cache.set`` with an initial value of 1 and the appropriate TTL.
    The race window between "key doesn't exist" and "set(1)" is short
    and the worst case is undercount-by-one, which we tolerate for a
    quota counter.
    """
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, 1, ttl)


def snapshot(request) -> dict:
    """Return current counter values for debugging / status display."""
    ip = get_client_ip(request)
    hour = _hour_bucket()
    day = _day_bucket()
    return {
        "ip": ip,
        "ip_hourly": cache.get(f"llm:ip:{ip}:{hour}", 0) or 0,
        "global_hourly": cache.get(f"llm:global:hour:{hour}", 0) or 0,
        "global_daily": cache.get(f"llm:global:day:{day}", 0) or 0,
        "limits": {
            "ip_hourly": _env_int("DJANGO_NL_LLM_PER_IP_HOURLY", 30),
            "global_hourly": _env_int("DJANGO_NL_LLM_GLOBAL_HOURLY", 500),
            "global_daily": _env_int("DJANGO_NL_LLM_GLOBAL_DAILY", 2000),
        },
    }
