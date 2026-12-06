import pytest
from django.contrib.auth.models import AnonymousUser
from rest_framework.test import APIRequestFactory

from accounts.tests.factories import CountryAdminFactory, LEPAdminFactory, UserFactory
from api.v1.permissions import IsLEPAdmin, IsLEPAdminOrCountryAdmin

pytestmark = pytest.mark.django_db


def allowed(permission_class, user) -> bool:
    request = APIRequestFactory().get("/")
    request.user = user
    return permission_class().has_permission(request, view=None)


@pytest.mark.parametrize(
    ("factory", "lep_only", "lep_or_country_admin"),
    [
        (LEPAdminFactory, True, True),
        (CountryAdminFactory, False, True),
        (UserFactory, False, False),  # Country Officer
    ],
)
def test_role_permissions(factory, lep_only, lep_or_country_admin):
    user = factory()

    assert allowed(IsLEPAdmin, user) is lep_only
    assert allowed(IsLEPAdminOrCountryAdmin, user) is lep_or_country_admin


@pytest.mark.parametrize("permission", [IsLEPAdmin, IsLEPAdminOrCountryAdmin])
def test_anonymous_and_missing_users_are_refused(permission):
    assert allowed(permission, AnonymousUser()) is False
    assert allowed(permission, None) is False
