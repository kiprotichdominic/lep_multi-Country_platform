"""Every API failure uses the same envelope and never leaks internals."""

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.urls import reverse
from rest_framework import exceptions
from rest_framework.test import APIClient, APIRequestFactory, force_authenticate
from rest_framework.views import APIView

from accounts.tests.factories import UserFactory
from api.exceptions import api_exception_handler
from records.services import InvalidTransition


def handle(exc):
    return api_exception_handler(exc, {})


def envelope(response):
    body = response.data
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message", "details"}
    return body["error"]


class TestDomainErrors:
    def test_service_field_errors_become_400_validation_error(self):
        response = handle(ValidationError({"beneficiary_reference": ["Already exists."]}))

        assert response.status_code == 400
        assert envelope(response) == {
            "code": "validation_error",
            "message": "Invalid input.",
            "details": {"beneficiary_reference": ["Already exists."]},
        }

    def test_non_field_service_errors_are_wrapped(self):
        response = handle(ValidationError("Something is wrong."))

        assert envelope(response)["details"] == {"non_field_errors": ["Something is wrong."]}

    def test_invalid_transition_carries_from_to_and_allowed(self):
        exc = InvalidTransition("registered", "enrolled", ("verified", "rejected"), "Essos")

        response = handle(exc)

        assert response.status_code == 400
        assert envelope(response) == {
            "code": "invalid_transition",
            "message": "Transition registered → enrolled is not allowed in Essos.",
            "details": {
                "from": "registered",
                "to": "enrolled",
                "allowed": ["verified", "rejected"],
            },
        }

    def test_service_permission_denied_becomes_403(self):
        response = handle(PermissionDenied("internal reason"))

        assert response.status_code == 403
        error = envelope(response)
        assert error["code"] == "permission_denied"
        assert "internal reason" not in error["message"]


class TestHttpErrors:
    @pytest.mark.parametrize(
        ("exc", "status", "code"),
        [
            (exceptions.NotAuthenticated(), 401, "not_authenticated"),
            (exceptions.PermissionDenied(), 403, "permission_denied"),
            (exceptions.NotFound(), 404, "not_found"),
            (exceptions.MethodNotAllowed("DELETE"), 405, "method_not_allowed"),
            (exceptions.ParseError(), 400, "parse_error"),
        ],
    )
    def test_standard_errors_use_the_envelope(self, exc, status, code):
        response = handle(exc)

        assert response.status_code == status
        assert envelope(response)["code"] == code

    def test_throttled_includes_retry_after(self):
        response = handle(exceptions.Throttled(wait=42))

        assert response.status_code == 429
        assert envelope(response)["details"] == {"retry_after": 42}
        assert response["Retry-After"] == "42"


@pytest.mark.django_db
class TestUnexpectedErrors:
    def test_crash_returns_generic_500_without_details(self, caplog):
        class Boom(APIView):
            def get(self, request):
                raise RuntimeError("secret connection string postgres://u:p@db")

        request = APIRequestFactory().get("/api/v1/boom/")
        force_authenticate(request, user=UserFactory())

        response = Boom.as_view()(request)

        assert response.status_code == 500
        assert envelope(response) == {
            "code": "server_error",
            "message": "An unexpected error occurred.",
            "details": None,
        }
        assert "secret" not in str(response.data)
        assert "secret connection string" in caplog.text  # logged for operators

    def test_unknown_api_url_returns_json_404(self):
        response = APIClient().get("/api/v1/does-not-exist/")

        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"

    def test_unknown_page_outside_api_is_not_json(self, client):
        response = client.get("/does-not-exist/")

        assert response.status_code == 404
        assert not response["Content-Type"].startswith("application/json")

    def test_wrong_method_on_real_endpoint(self):
        api = APIClient()
        api.force_authenticate(UserFactory())

        response = api.post(reverse("api:v1:me"), {}, format="json")

        assert response.status_code == 405
        assert response.json()["error"]["code"] == "method_not_allowed"
