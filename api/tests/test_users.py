"""GET /api/v1/users/: role permission, country scoping, safe fields, filters."""

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from accounts.tests.factories import CountryAdminFactory, LEPAdminFactory, UserFactory
from countries.tests.factories import CountryFactory

pytestmark = pytest.mark.django_db

LIST = reverse("api:v1:user-list")

NEVER_RETURNED = {
    "password",
    "is_superuser",
    "is_staff",
    "user_permissions",
    "groups",
    "last_login",
    "date_joined",
}


def client_for(user):
    api = APIClient()
    api.force_authenticate(user)
    return api


def usernames(response):
    return [row["username"] for row in response.json()["results"]]


@pytest.fixture
def world():
    wes = CountryFactory(code="WES", name="Westeros")
    ess = CountryFactory(code="ESS", name="Essos")
    users = {
        "hq": LEPAdminFactory(username="hq_admin", is_staff=True, is_superuser=True),
        "ess_admin": CountryAdminFactory(username="essos_admin", country=ess),
        "ess_officer": UserFactory(username="essos_officer", country=ess, first_name="Missandei"),
        "ess_old": UserFactory(username="essos_retired", country=ess, is_active=False),
        "wes_admin": CountryAdminFactory(username="westeros_admin", country=wes),
        "wes_officer": UserFactory(username="westeros_officer", country=wes),
    }
    return {"WES": wes, "ESS": ess, **users}


class TestWhoMayList:
    def test_anonymous_is_401(self, world):
        assert APIClient().get(LIST).status_code == 401

    def test_country_officer_is_403(self, world):
        response = client_for(world["ess_officer"]).get(LIST)

        assert response.status_code == 403
        assert response.json()["error"] == {
            "code": "permission_denied",
            "message": "Only LEP Administrators and Country Administrators can access this.",
            "details": None,
        }

    def test_lep_admin_sees_every_account(self, world):
        response = client_for(world["hq"]).get(LIST)

        assert response.status_code == 200
        assert response.json()["count"] == 6

    def test_country_admin_sees_only_their_countrys_accounts(self, world):
        response = client_for(world["ess_admin"]).get(LIST)

        assert usernames(response) == ["essos_admin", "essos_officer", "essos_retired"]

    def test_country_admin_never_sees_lep_admins_or_other_countries(self, world):
        names = usernames(client_for(world["wes_admin"]).get(LIST))

        assert "hq_admin" not in names
        assert not any(name.startswith("essos") for name in names)

    def test_demoting_an_admin_takes_effect_on_the_next_request(self, world):
        admin = world["ess_admin"]
        api = client_for(admin)
        assert api.get(LIST).status_code == 200

        admin.role = "COUNTRY_OFFICER"
        admin.save()

        assert api.get(LIST).status_code == 403

    @pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
    def test_users_are_read_only_through_the_api(self, world, method):
        response = getattr(client_for(world["hq"]), method)(LIST, {}, format="json")

        assert response.status_code == 405


class TestFields:
    def test_rows_contain_profile_role_and_country(self, world):
        rows = client_for(world["ess_admin"]).get(LIST, {"search": "Missandei"}).json()["results"]

        assert rows == [
            {
                "id": world["ess_officer"].pk,
                "username": "essos_officer",
                "first_name": "Missandei",
                "last_name": "",
                "email": "essos_officer@example.org",
                "role": "COUNTRY_OFFICER",
                "role_display": "Country Officer",
                "country": {"id": world["ESS"].pk, "code": "ESS", "name": "Essos"},
                "is_active": True,
            }
        ]

    def test_sensitive_fields_are_never_returned(self, world):
        rows = client_for(world["hq"]).get(LIST).json()["results"]

        assert all(not NEVER_RETURNED & set(row) for row in rows)
        assert "pbkdf2" not in str(rows) and "md5" not in str(rows)

    def test_lep_admin_rows_have_no_country(self, world):
        rows = client_for(world["hq"]).get(LIST, {"role": "LEP_ADMIN"}).json()["results"]

        assert rows[0]["country"] is None


class TestFilters:
    @pytest.mark.parametrize(
        ("params", "expected"),
        [
            ({"role": "COUNTRY_ADMIN"}, ["essos_admin", "westeros_admin"]),
            ({"country": "WES"}, ["westeros_admin", "westeros_officer"]),
            ({"is_active": "false"}, ["essos_retired"]),
            ({"search": "officer"}, ["essos_officer", "westeros_officer"]),
            ({"search": "missan"}, ["essos_officer"]),
        ],
    )
    def test_filters_for_lep_admin(self, world, params, expected):
        assert usernames(client_for(world["hq"]).get(LIST, params)) == expected

    def test_default_order_is_username_and_can_be_reversed(self, world):
        api = client_for(world["hq"])

        ascending = usernames(api.get(LIST))
        descending = usernames(api.get(LIST, {"ordering": "-username"}))

        assert ascending == sorted(ascending)
        assert descending == ascending[::-1]

    def test_filters_cannot_widen_a_country_admins_scope(self, world):
        api = client_for(world["ess_admin"])

        assert usernames(api.get(LIST, {"country": "WES"})) == []
        assert usernames(api.get(LIST, {"role": "LEP_ADMIN"})) == []

    @pytest.mark.parametrize(
        "params", [{"role": "SUPERUSER"}, {"is_active": "yes"}, {"ordering": "password"}]
    )
    def test_invalid_filter_values_are_400(self, world, params):
        response = client_for(world["hq"]).get(LIST, params)

        assert response.status_code == 400
        assert set(params) <= set(response.json()["error"]["details"])


class TestQueryCount:
    def test_list_query_count_is_fixed(self, world, django_assert_num_queries):
        UserFactory.create_batch(10, country=world["ESS"])
        api = client_for(world["hq"])

        with django_assert_num_queries(2):  # count + one page with countries joined
            api.get(LIST)
