"""Shared settings (imported by dev/prod/test)."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-secret-do-not-use-in-prod")
DEBUG = False
ALLOWED_HOSTS: list[str] = []

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "apps.core",
    "apps.courses",
    "apps.planner",
    "apps.graduation",
    "apps.teacher",
    "apps.reviews",
    "apps.personalization",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "apps.core.middleware.MobileDetectionMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

# Friendly zh-TW page instead of the bare 「禁止 (403)」 — the usual
# trigger is a stale form after an account switch in another tab (see
# apps.core.views.csrf_failure).
CSRF_FAILURE_VIEW = "apps.core.views.csrf_failure"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                # UC-17: pick the current TimetableTheme + emit its
                # CSS variable overrides via base.html.
                "apps.personalization.services.theme_context",
                # Expose ``is_teacher`` so the desktop nav can switch
                # its link set without each page re-running the lookup.
                "apps.core.context_processors.is_teacher",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

LANGUAGE_CODE = "zh-hant"
TIME_ZONE = "Asia/Taipei"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- trusted proxies ---------------------------------------------------------
# Addresses / CIDR ranges (comma-separated in DJANGO_TRUSTED_PROXY_IPS) whose
# forwarded client-IP headers may be believed. Anything else that sends
# ``CF-Connecting-IP`` is just a client typing a header, so the per-IP LLM
# rate limiter keys on REMOTE_ADDR instead (see
# apps.courses.services.llm_throttle.get_client_ip). Empty default = trust
# nothing, so an unconfigured deployment cannot be spoofed.
TRUSTED_PROXY_IPS = [
    p.strip() for p in os.environ.get("DJANGO_TRUSTED_PROXY_IPS", "").split(",")
    if p.strip()
]

# --- logging (observability, review F19) -------------------------------------
# Prod runs DEBUG=False, where Django's default console handler is gated
# behind ``require_debug_true`` and ``mail_admins`` no-ops without ADMINS —
# so uncaught-exception tracebacks never reached the Railway logs and 500s
# were undiagnosable. This config sends everything to a plain stdout console
# handler with NO debug filter, which gunicorn (--access-logfile -) and
# Railway then collect. Level is env-tunable via DJANGO_LOG_LEVEL (default
# INFO); the loggers below deliberately keep the default propagate=True so
# their records reach the root console handler (and pytest's caplog).
DJANGO_LOG_LEVEL = os.environ.get("DJANGO_LOG_LEVEL", "INFO").upper()

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "console": {
            "format": "{levelname} {asctime} {name} {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "stream": "ext://sys.stdout",
            "formatter": "console",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": DJANGO_LOG_LEVEL,
    },
    "loggers": {
        # Strip Django's DEFAULT_LOGGING ``django`` logger of its own handlers
        # (a require_debug_true console + mail_admins) so records flow only to
        # the root console handler above — otherwise DEBUG=True emits every
        # django.request record twice (once here, once at root). propagate
        # stays True so the records still reach root.
        "django": {
            "handlers": [],
            "level": DJANGO_LOG_LEVEL,
            "propagate": True,
        },
        # Uncaught view exceptions (the 500 tracebacks) land here at ERROR.
        "django.request": {
            "level": "ERROR",
        },
        # First-party application loggers.
        "apps": {
            "level": DJANGO_LOG_LEVEL,
        },
        "domain": {
            "level": DJANGO_LOG_LEVEL,
        },
    },
}
