"""Settings for the automated test suite.

Uses SQLite unless DATABASE_URL is set, so the suite can also be run against
PostgreSQL (e.g. in CI) without changes.
"""

from .base import *  # noqa: F401,F403

DEBUG = False

# Fast hashing keeps user-heavy tests quick; never use outside tests.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

# Isolated in-memory cache so rate-limit counters never leak between runs.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "lep-test",
    }
}

LOGGING["root"]["level"] = "WARNING"  # noqa: F405

# Serve static files from finders; tests never run collectstatic.
WHITENOISE_AUTOREFRESH = True
