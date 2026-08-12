"""Production settings — Railway + Cloudflare Pages (option 2).

Architecture:

  User
   │
   ├── yourdomain.com  ──── Cloudflare DNS proxy ──── Railway (Django + Postgres)
   │                                                      │
   │                                                      └── WhiteNoise (fallback
   │                                                          static serving)
   │
   └── static.yourdomain.com  ─── Cloudflare Pages ───  staticfiles/  (CSS / JS /
                                                        icons / planner-app.jsx)

The Cloudflare Pages site is built independently from the same repo
(see ``wrangler.toml``) and serves ``STATIC_URL``. WhiteNoise stays
mounted so the Railway origin can still answer ``/static/*`` if the CF
deploy is lagging or someone hits the origin directly — but in the
happy path browsers never touch Railway for static assets.

Env vars (set in Railway dashboard):

    DJANGO_SECRET_KEY     — required, long random string
    DJANGO_ALLOWED_HOSTS  — comma-separated; include the .railway.app
                            hostname AND any custom domain
    DATABASE_URL          — Railway injects this automatically when you
                            attach the Postgres add-on
    STATIC_URL            — absolute URL to the CF Pages deploy, e.g.
                            ``https://static.yourdomain.com/`` or
                            ``https://ntnu-coursehub-static.pages.dev/``
                            (must end in ``/``). Leave unset to fall
                            back to ``/static/`` served by WhiteNoise.
    CSRF_TRUSTED_ORIGINS  — optional, comma-separated; defaults to the
                            ALLOWED_HOSTS prefixed with https://.
    DJANGO_TRUSTED_PROXY_IPS
                          — optional, comma-separated addresses or CIDR
                            ranges of the reverse proxies in front of
                            this service. Only requests arriving from
                            one of these peers get their
                            ``CF-Connecting-IP`` header believed as the
                            real client address (see
                            ``TRUSTED_PROXY_IPS`` in base.py). Leave
                            unset while the Railway origin is directly
                            reachable — trusting nothing is the safe
                            default.
"""
from __future__ import annotations

import logging
import os

import dj_database_url

from .base import *  # noqa: F401, F403
from .base import MIDDLEWARE

# --- required runtime env ----------------------------------------------------
DEBUG = False
SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]
ALLOWED_HOSTS = [
    h.strip() for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "").split(",")
    if h.strip()
]
if not ALLOWED_HOSTS:
    # Railway sets RAILWAY_PUBLIC_DOMAIN for every service. Fall back to
    # that so a fresh deploy isn't bricked by a missing env var.
    railway_host = os.environ.get("RAILWAY_PUBLIC_DOMAIN")
    if railway_host:
        ALLOWED_HOSTS = [railway_host]

# --- database ----------------------------------------------------------------
DATABASES = {
    "default": dj_database_url.config(
        # Honors $DATABASE_URL when present. ssl_require=False so local
        # docker-compose ``postgres://oopad:oopad@localhost/oopad`` still
        # works for sanity-checking prod settings in dev.
        conn_max_age=600,
        ssl_require=False,
    ),
}

# --- static files ------------------------------------------------------------
# STATIC_URL must end with "/" per Django's contract. Default to the
# WhiteNoise-served origin path if no CF Pages URL is configured yet so
# the site is still functional on first deploy.
STATIC_URL = os.environ.get("STATIC_URL", "/static/")
if not STATIC_URL.endswith("/"):
    STATIC_URL += "/"

# Content-hashed filenames + brotli/gzip pre-compression. Django 5
# wants this expressed via STORAGES, not the older STATICFILES_STORAGE
# setting. ``{% static %}`` resolves to the hashed URL so cache busting
# works whether the request lands on Cloudflare Pages or WhiteNoise.
# Build-time output goes into STATIC_ROOT and ships in both the Railway
# image and the CF Pages deploy (identical content + manifest).
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}
STATIC_ROOT = os.environ.get(
    "STATIC_ROOT", str(BASE_DIR / "staticfiles"),  # noqa: F405 — BASE_DIR is from base.py
)

# WhiteNoise must run AFTER SecurityMiddleware but BEFORE everything
# else, per the WhiteNoise docs.
MIDDLEWARE.insert(
    MIDDLEWARE.index("django.middleware.security.SecurityMiddleware") + 1,
    "whitenoise.middleware.WhiteNoiseMiddleware",
)

# --- security / proxy headers ------------------------------------------------
# Cloudflare and Railway both terminate TLS upstream. Trust the standard
# ``X-Forwarded-Proto`` header so request.is_secure() reports correctly.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
# Django-level HTTPS redirect is OFF by default because Railway's edge
# (and Cloudflare in front of it when proxied) already 301 HTTP → HTTPS.
# Leaving it ON broke Railway's internal health check, which talks
# plain HTTP to the gunicorn container without `X-Forwarded-Proto:
# https`, so Django saw HTTP and 301'd every probe — Railway treats
# 301 on the health check as failed and the deployment never goes
# Active. Set DJANGO_SECURE_SSL_REDIRECT=true to opt back in if the
# edge stack ever changes and belt-and-suspenders enforcement is
# needed at the Django layer too.
SECURE_SSL_REDIRECT = os.environ.get(
    "DJANGO_SECURE_SSL_REDIRECT", "false",
).lower() in ("1", "true", "yes")
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
# HSTS — start short so a misconfigured cert doesn't lock browsers out.
SECURE_HSTS_SECONDS = 3600
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = False

# CSRF needs every origin Django might receive POSTs from. Default to
# the ALLOWED_HOSTS prefixed with https://; override via env when serving
# from a custom domain that doesn't match ALLOWED_HOSTS verbatim.
_csrf_env = os.environ.get("CSRF_TRUSTED_ORIGINS", "")
if _csrf_env:
    CSRF_TRUSTED_ORIGINS = [o.strip() for o in _csrf_env.split(",") if o.strip()]
else:
    CSRF_TRUSTED_ORIGINS = [f"https://{h}" for h in ALLOWED_HOSTS if h]

# Shared cache across gunicorn workers. The default per-process
# LocMemCache would give each of the 3 workers (see railway.json
# startCommand --workers 3) its own counters, so the NL-search LLM
# rate limiter's "global" caps would actually permit 3x the configured
# limit. Back the cache with Postgres so every worker shares one set of
# counters. The cache table is created by ``createcachetable`` in
# railway.json's preDeployCommand.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "django_cache",
    },
}

# --- optional error tracking (Sentry, review F19) ----------------------------
# Gated entirely on SENTRY_DSN: unset → no import, no init, zero overhead and
# no new hard dependency. sentry-sdk is intentionally NOT added to
# pyproject.toml/uv.lock yet, to keep the deploy image and lockfile unchanged
# (priority: do not risk the current deployment). To turn it on in production:
#
#     1. uv add sentry-sdk          # adds the dep + updates uv.lock
#     2. set SENTRY_DSN in the Railway dashboard
#
# The block below then initializes automatically on the next deploy. Until the
# SDK is present it fails soft: if DSN is set but the package is missing we log
# a warning (which the F19 LOGGING config now surfaces) instead of crashing.
SENTRY_DSN = os.environ.get("SENTRY_DSN", "").strip()
if SENTRY_DSN:
    try:
        import sentry_sdk
        from sentry_sdk.integrations.django import DjangoIntegration

        sentry_sdk.init(
            dsn=SENTRY_DSN,
            integrations=[DjangoIntegration()],
            send_default_pii=False,
            traces_sample_rate=float(
                os.environ.get("SENTRY_TRACES_SAMPLE_RATE", "0"),
            ),
        )
    except ImportError:
        logging.getLogger("apps").warning(
            "SENTRY_DSN is set but sentry-sdk is not installed; error "
            "tracking is disabled. Run `uv add sentry-sdk` to enable.",
        )
