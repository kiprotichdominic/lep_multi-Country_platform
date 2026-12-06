"""Pagination, secure defaults and API documentation."""

import pytest
from django.conf import settings
from django.urls import reverse
from rest_framework import exceptions
from rest_framework.request import Request
from rest_framework.test import APIClient, APIRequestFactory

from accounts.tests.factories import LEPAdminFactory, UserFactory
from api.pagination import StandardPagination


def paginate(query: str, items=range(250)):
    request = Request(APIRequestFactory().get(f"/items/{query}"))
    return StandardPagination().paginate_queryset(list(items), request)


class TestPagination:
    def test_default_page_size_is_25(self):
        assert len(paginate("")) == 25

    def test_client_can_choose_page_size(self):
        assert len(paginate("?page_size=50")) == 50

    def test_page_size_is_capped_at_100(self):
        assert len(paginate("?page_size=5000")) == 100

    def test_out_of_range_page_is_not_found(self):
        with pytest.raises(exceptions.NotFound):
            paginate("?page=999")


class TestSecureDefaults:
    def test_endpoints_require_authentication_unless_they_opt_out(self):
        assert settings.REST_FRAMEWORK["DEFAULT_PERMISSION_CLASSES"] == [
            "rest_framework.permissions.IsAuthenticated"
        ]

    def test_api_speaks_json_only(self):
        assert settings.REST_FRAMEWORK["DEFAULT_RENDERER_CLASSES"] == [
            "rest_framework.renderers.JSONRenderer"
        ]


@pytest.mark.django_db
class TestDocs:
    def test_schema_and_docs_need_login_outside_development(self):
        api = APIClient()

        assert api.get(reverse("api:v1:schema")).status_code == 401
        assert api.get(reverse("api:v1:docs")).status_code == 401

    def test_lep_admin_can_read_schema_and_docs(self):
        api = APIClient()
        api.force_authenticate(LEPAdminFactory())

        schema = api.get(reverse("api:v1:schema"), HTTP_ACCEPT="application/vnd.oai.openapi")
        docs = api.get(reverse("api:v1:docs"))

        assert schema.status_code == 200
        assert b"/api/v1/auth/token/" in schema.content
        assert docs.status_code == 200

    def test_other_users_cannot_read_schema_or_docs(self, client):
        officer = UserFactory()
        api = APIClient()
        api.force_authenticate(officer)
        client.force_login(officer)

        assert api.get(reverse("api:v1:schema")).status_code == 403
        docs = client.get(reverse("api:v1:docs"))
        assert docs.status_code == 403
        assert "Not allowed" in docs.content.decode()  # the app's 403 page, not raw JSON
