"""Local development settings."""

from .base import *  # noqa: F401,F403
from .base import SPECTACULAR_SETTINGS, env_bool

DEBUG = env_bool("DJANGO_DEBUG", True)

# Open API docs locally so the Swagger UI loads before logging in.
SPECTACULAR_SETTINGS = {
    **SPECTACULAR_SETTINGS,
    "SERVE_PERMISSIONS": ["rest_framework.permissions.AllowAny"],
}
