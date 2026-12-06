"""GET /api/v1/countries/ and /api/v1/countries/{id}/: scoping, contents, filters."""

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from accounts.tests.factories import CountryAdminFactory, LEPAdminFactory, UserFactory
from countries.tests.factories import (
    CountryConfigurationFactory,
    CountryFactory,
    DistrictFactory,
    ProgramFactory,
)

pytestmark = pytest.mark.django_db

LIST = reverse("api:v1:country-list")


def detail(country_or_id):
    return reverse("api:v1:country-detail", args=[getattr(country_or_id, "pk", country_or_id)])


@pytest.fixture
def world():
    westeros = CountryFactory(code="WES", name="Westeros")
    essos = CountryFactory(code="ESS", name="Essos", timezone="Africa/Nairobi", currency="ESD")
    ulthos = CountryFactory(code="ULT", name="Ulthos")
    CountryConfigurationFactory(
        country=ulthos,
        workflow="with_review",
        extra_fields=["household_size", "village"],
        required_fields=["household_size"],
    )
    DistrictFactory(country=essos, code="MEE", name="Meereen")
    ProgramFactory(country=essos, code="CASH", name="Cash Transfers")
    ProgramFactory(country=essos, code="OLD", name="Old Program", is_active=False)
    return {"WES": westeros, "ESS": essos, "ULT": ulthos}


def client_for(user):
    api = APIClient()
    api.force_authenticate(user)
    return api


def codes(response):
    return [row["code"] for row in response.json()["results"]]


class TestAccess:
    def test_anonymous_is_rejected(self, world):
        assert APIClient().get(LIST).status_code == 401
        assert APIClient().get(detail(world["ESS"])).status_code == 401

    def test_lep_admin_lists_every_country_alphabetically(self, world):
        response = client_for(LEPAdminFactory()).get(LIST)

        assert response.status_code == 200
        assert codes(response) == ["ESS", "ULT", "WES"]
        assert set(response.json()) == {"count", "next", "previous", "results"}

    @pytest.mark.parametrize("factory", [UserFactory, CountryAdminFactory])
    def test_country_users_list_only_their_own_country(self, world, factory):
        user = factory(country=world["ESS"])

        response = client_for(user).get(LIST)

        assert codes(response) == ["ESS"]
        assert response.json()["count"] == 1

    def test_own_country_detail_is_visible(self, world):
        response = client_for(UserFactory(country=world["ESS"])).get(detail(world["ESS"]))

        assert response.status_code == 200
        assert response.json()["code"] == "ESS"

    def test_other_countrys_detail_is_404_not_403(self, world):
        essos_officer = client_for(UserFactory(country=world["ESS"]))

        other = essos_officer.get(detail(world["WES"]))
        missing = essos_officer.get(detail(999999))

        assert other.status_code == missing.status_code == 404
        assert other.json() == missing.json()  # indistinguishable from "does not exist"

    def test_lep_admin_can_open_any_country(self, world):
        api = client_for(LEPAdminFactory())

        assert all(api.get(detail(c)).status_code == 200 for c in world.values())

    def test_non_numeric_id_is_404(self, world):
        api = client_for(LEPAdminFactory())

        assert api.get(f"{LIST}ESS/").status_code == 404

    @pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
    def test_countries_are_read_only(self, world, method):
        api = client_for(LEPAdminFactory())
        url = LIST if method == "post" else detail(world["ESS"])

        response = getattr(api, method)(url, {}, format="json")

        assert response.status_code == 405
        assert response.json()["error"]["code"] == "method_not_allowed"


class TestDetailContents:
    def test_list_rows_are_compact(self, world):
        row = client_for(LEPAdminFactory()).get(LIST).json()["results"][0]

        assert set(row) == {"id", "code", "name", "is_active"}

    def test_detail_includes_reference_data(self, world):
        body = client_for(LEPAdminFactory()).get(detail(world["ESS"])).json()

        assert body["timezone"] == "Africa/Nairobi"
        assert body["currency"] == "ESD"
        assert body["districts"] == [{"code": "MEE", "name": "Meereen"}]
        assert {"code": "OLD", "name": "Old Program", "is_active": False} in body["programs"]

    def test_country_without_configuration_shows_default_rules(self, world):
        config = client_for(LEPAdminFactory()).get(detail(world["ESS"])).json()["configuration"]

        assert config["workflow"] == "standard"
        assert config["version"] == 1
        assert config["reference_example"] == "ESS-000001"
        assert config["initial_status"] == "registered"
        assert config["transitions"]["registered"] == ["verified", "rejected"]
        assert config["extra_fields"] == {}

    def test_configured_rules_tell_clients_what_to_send(self, world):
        config = client_for(LEPAdminFactory()).get(detail(world["ULT"])).json()["configuration"]

        assert config["workflow"] == "with_review"
        assert "pending_review" in config["statuses"]
        assert config["extra_fields"]["household_size"] == {
            "type": "integer",
            "label": "Household size",
            "required": True,
            "min": 1,
            "max": 50,
        }
        assert config["extra_fields"]["village"]["required"] is False


class TestFilters:
    def test_filter_by_active_flag(self, world):
        world["ULT"].is_active = False
        world["ULT"].save()
        api = client_for(LEPAdminFactory())

        assert codes(api.get(LIST, {"is_active": "false"})) == ["ULT"]
        assert codes(api.get(LIST, {"is_active": "true"})) == ["ESS", "WES"]

    @pytest.mark.parametrize(
        ("term", "expected"),
        [("ess", ["ESS"]), ("WES", ["WES"]), ("thos", ["ULT"]), ("os", ["ESS", "ULT", "WES"])],
    )
    def test_search_by_name_or_code(self, world, term, expected):
        assert codes(client_for(LEPAdminFactory()).get(LIST, {"search": term})) == expected

    def test_filters_cannot_widen_a_country_users_scope(self, world):
        essos_officer = client_for(UserFactory(country=world["ESS"]))

        assert codes(essos_officer.get(LIST, {"search": "WES"})) == []

    def test_invalid_filter_value_is_400(self, world):
        response = client_for(LEPAdminFactory()).get(LIST, {"is_active": "maybe"})

        assert response.status_code == 400
        assert response.json()["error"]["code"] == "validation_error"
        assert "is_active" in response.json()["error"]["details"]


class TestQueryCount:
    def test_list_does_not_grow_with_the_number_of_countries(
        self, world, django_assert_num_queries
    ):
        CountryFactory.create_batch(20)
        api = client_for(LEPAdminFactory())

        with django_assert_num_queries(2):  # count + one page
            api.get(LIST)

    def test_detail_uses_a_fixed_number_of_queries(self, world, django_assert_num_queries):
        for i in range(10):
            DistrictFactory(country=world["ESS"], code=f"X{i}")
        api = client_for(LEPAdminFactory())

        with django_assert_num_queries(3):  # country+configuration, districts, programs
            api.get(detail(world["ESS"]))
