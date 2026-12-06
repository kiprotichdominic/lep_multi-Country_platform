"""
Rate limits: protection against brute force, scraping and runaway clients.
Counters live in the Django cache. With ``REDIS_URL`` set they are shared by
every worker and container; the in-memory fallback is per process (fine for
development, not for production: see docs/ARCHITECTURE.md §7).

Client IPs come from ``REMOTE_ADDR`` unless ``NUM_PROXIES`` says how many
trusted proxies sit in front. Otherwise a client could send a fake
``X-Forwarded-For`` header and get a fresh IP-based limit on every request.
"""

from __future__ import annotations

import logging

from rest_framework.throttling import SimpleRateThrottle, UserRateThrottle

logger = logging.getLogger("api.throttling")


class LoggedThrottleMixin:
    """Log every refusal so operators can see abuse (ARCHITECTURE §9)."""

    def throttle_failure(self):
        logger.warning(
            "Rate limit hit: scope=%s key=%s",
            self.scope,
            getattr(self, "key", None),
        )
        return super().throttle_failure()


class LoginRateThrottle(LoggedThrottleMixin, SimpleRateThrottle):
    """Login attempts per client IP, authenticated or not."""

    scope = "auth"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class LoginUsernameRateThrottle(LoggedThrottleMixin, SimpleRateThrottle):
    """Login attempts per target username, whatever IP they come from.

    Stops a distributed attack on one account that per-IP limits alone miss.
    """

    scope = "auth_username"

    def get_cache_key(self, request, view):
        username = _submitted_username(request)
        if not username:
            return None  # nothing to count (the request will fail validation anyway)
        return self.cache_format % {"scope": self.scope, "ident": username.strip().lower()}


class RecordCreateRateThrottle(LoggedThrottleMixin, UserRateThrottle):
    """Record registrations per user, on top of the general per-user limit."""

    scope = "record_create"


def _submitted_username(request) -> str | None:
    data = getattr(request, "data", None)  # DRF request (JSON body)
    if data is None:
        data = request.POST  # plain Django request (HTML login forms)
    value = data.get("username") if hasattr(data, "get") else None
    return value if isinstance(value, str) else None


LOGIN_THROTTLES = (LoginRateThrottle, LoginUsernameRateThrottle)


def login_wait_seconds(request) -> int | None:
    """For HTML login views: seconds to wait if the attempt is over a limit, else None."""
    waits = []
    for throttle_class in LOGIN_THROTTLES:
        throttle = throttle_class()
        if not throttle.allow_request(request, view=None):
            waits.append(throttle.wait() or 1)
    return int(max(waits)) + 1 if waits else None
