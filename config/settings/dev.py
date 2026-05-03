"""Development settings — local PostgreSQL via docker-compose."""
from .base import *  # noqa: F403, F401

DEBUG = True
ALLOWED_HOSTS = ["localhost", "127.0.0.1"]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": "oopad",
        "USER": "oopad",
        "PASSWORD": "oopad",
        "HOST": "localhost",
        "PORT": "5432",
    }
}
