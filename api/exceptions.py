"""One error format for every API failure.

Every error response, whatever raised it, has the same shape::

    {"error": {"code": "validation_error", "message": "Invalid input.", "details": {...}}}

Clients can branch on ``code`` (stable, machine-readable) and show ``message``.
Unexpected exceptions become a generic 500: the real error goes to the logs,
never to the client, so stack traces, SQL and internal identifiers cannot leak.
"""

from __future__ import annotations

import logging
from typing import Any

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import Http404, JsonResponse
from rest_framework import exceptions, status
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from records.services import InvalidTransition

logger = logging.getLogger("api")


def error_body(code: str, message: str, details: Any = None) -> dict:
    return {"error": {"code": code, "message": message, "details": details}}


def api_exception_handler(exc: Exception, context: dict) -> Response:
    # Domain errors from the services layer (Django exceptions) -> API errors.
    if isinstance(exc, InvalidTransition):
        return Response(
            error_body(
                "invalid_transition",
                exc.messages[0],
                {"from": exc.from_status, "to": exc.to_status, "allowed": list(exc.allowed)},
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    if isinstance(exc, DjangoValidationError):
        if hasattr(exc, "error_dict"):
            details = exc.message_dict
        else:
            details = {"non_field_errors": exc.messages}
        exc = exceptions.ValidationError(details)
    elif isinstance(exc, DjangoPermissionDenied):
        exc = exceptions.PermissionDenied()

    response = drf_exception_handler(exc, context)
    if response is None:
        logger.exception("Unhandled API error", exc_info=exc)
        return Response(
            error_body("server_error", "An unexpected error occurred."),
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    response.data = _format(exc, response)
    return response


def _format(exc: Exception, response: Response) -> dict:
    if isinstance(exc, exceptions.ValidationError):
        return error_body("validation_error", "Invalid input.", response.data)
    if isinstance(exc, exceptions.Throttled):
        return error_body("throttled", _message(exc), {"retry_after": exc.wait and int(exc.wait)})
    if isinstance(exc, Http404):
        return error_body("not_found", "Not found.")
    if isinstance(exc, exceptions.APIException):
        return error_body(exc.default_code, _message(exc))
    return error_body("error", "Request failed.")


def _message(exc: exceptions.APIException) -> str:
    detail = exc.detail
    # simplejwt nests its message ({"detail": ..., "code": ..., "messages": [...]});
    # only the human message is returned, never token internals.
    if isinstance(detail, dict):
        return str(detail.get("detail", exc.default_detail))
    if isinstance(detail, list):
        return str(detail[0]) if detail else str(exc.default_detail)
    return str(detail)


# --- Non-DRF errors under /api/ (unknown URL, crash before a view runs) -------------


def json_not_found(request, exception=None):
    return JsonResponse(error_body("not_found", "Not found."), status=404)


def json_server_error(request):
    return JsonResponse(error_body("server_error", "An unexpected error occurred."), status=500)
