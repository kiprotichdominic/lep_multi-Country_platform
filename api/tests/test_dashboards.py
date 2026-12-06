"""/api/v1/dashboard/ and /api/v1/countries/{id}/dashboard/ over HTTP."""

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from accounts.tests.factories import CountryAdminFactory, LEPAdminFactory, UserFactory
from countries.tests.factories import CountryFactory
from records.tests.factories import OperationalRecordFactory

pytestmark = pytest.mark.django_db

CONSOLIDATED = reverse("api:v1:dashboard")


def country_dashboard(country_or_id):
    return reverse("api:v1:country-dashboard", args=[getattr(country_or_id, "pk", country_or_id)])


def client_for(user):
    api = APIClient()
    api.force_authenticate(user)
    return api


@pytest.fixture
def world():
    wes, ess = CountryFactory(code="WES", name="Westeros"), CountryFactory(code="ESS", name="Essos")
    OperationalRecordFactory.create_batch(3, country=wes)
    OperationalRecordFactory.create_batch(2, country=ess)
    return {"WES": wes, "ESS": ess}


class TestConsolidated:
    def test_anonymous_is_401(self, world):
        assert APIClient().get(CONSOLIDATED).status_code == 401

    @pytest.mark.parametrize("factory", [UserFactory, CountryAdminFactory])
    def test_country_roles_are_403(self, world, factory):
        response = client_for(factory(country=world["ESS"])).get(CONSOLIDATED)

        assert response.status_code == 403
        assert response.json()["error"]["message"] == "Only LEP Administrators can access this."

    def test_lep_admin_gets_totals_computed_from_records(self, world):
        body = client_for(LEPAdminFactory()).get(CONSOLIDATED).json()

        totals = body["totals"]
        assert (totals["countries"], totals["beneficiaries"], totals["active"]) == (2, 5, 5)
        assert set(body["trend"]) == {"months", "total"} and len(body["trend"]["months"]) == 12
        assert all(len(row["trend"]) == 12 for row in body["countries"])
        assert [(c["code"], c["beneficiaries"]) for c in body["countries"]] == [
            ("ESS", 2),
            ("WES", 3),
        ]
        assert set(body) == {
            "generated_at",
            "window",
            "totals",
            "by_status",
            "trend",
            "countries",
        }

    def test_new_records_change_the_figures(self, world):
        api = client_for(LEPAdminFactory())
        before = api.get(CONSOLIDATED).json()["totals"]["beneficiaries"]

        OperationalRecordFactory(country=world["ESS"])

        assert api.get(CONSOLIDATED).json()["totals"]["beneficiaries"] == before + 1


class TestCountryDashboard:
    @pytest.mark.parametrize("factory", [UserFactory, CountryAdminFactory])
    def test_country_users_see_their_own_country(self, world, factory):
        response = client_for(factory(country=world["ESS"])).get(country_dashboard(world["ESS"]))

        assert response.status_code == 200
        assert response.json()["country"]["code"] == "ESS"
        assert response.json()["beneficiaries"] == 2

    def test_other_country_is_404_like_a_missing_one(self, world):
        api = client_for(UserFactory(country=world["ESS"]))

        other = api.get(country_dashboard(world["WES"]))
        missing = api.get(country_dashboard(999999))

        assert other.status_code == missing.status_code == 404
        assert other.json() == missing.json()

    def test_lep_admin_can_open_any_country(self, world):
        api = client_for(LEPAdminFactory())

        assert api.get(country_dashboard(world["WES"])).json()["beneficiaries"] == 3

    def test_response_shape(self, world):
        body = client_for(LEPAdminFactory()).get(country_dashboard(world["ESS"])).json()

        assert set(body) == {
            "generated_at",
            "window",
            "country",
            "beneficiaries",
            "active",
            "registered_last_30_days",
            "registered_previous_30_days",
            "by_status",
            "trend",
            "by_program",
            "by_district",
        }


class TestWindowParameters:
    @pytest.mark.parametrize("url", ["consolidated", "country"])
    def test_window_is_echoed_and_applied(self, world, url):
        api = client_for(LEPAdminFactory())
        target = CONSOLIDATED if url == "consolidated" else country_dashboard(world["ESS"])

        body = api.get(target, {"registered_from": "2999-01-01"}).json()

        assert body["window"] == {"registered_from": "2999-01-01", "registered_to": None}
        total = body["totals"]["beneficiaries"] if url == "consolidated" else body["beneficiaries"]
        assert total == 0

    @pytest.mark.parametrize(
        ("params", "field"),
        [
            ({"registered_from": "not-a-date"}, "registered_from"),
            ({"registered_from": "2026-06-01", "registered_to": "2026-01-01"}, "registered_to"),
            ({"country": "ESS"}, "country"),
        ],
    )
    def test_invalid_parameters_are_400(self, world, params, field):
        response = client_for(LEPAdminFactory()).get(CONSOLIDATED, params)

        assert response.status_code == 400
        assert field in response.json()["error"]["details"]
