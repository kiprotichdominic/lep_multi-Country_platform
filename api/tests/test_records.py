"""/api/v1/records/: scoping, filters, creation and status changes over HTTP."""

import datetime
import uuid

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
from records.models import OperationalRecord
from records.tests.factories import OperationalRecordFactory

pytestmark = pytest.mark.django_db

LIST = reverse("api:v1:record-list")


def detail(record_or_id):
    record_id = getattr(record_or_id, "public_id", record_or_id)
    return reverse("api:v1:record-detail", kwargs={"id": record_id})


def client_for(user):
    api = APIClient()
    api.force_authenticate(user)
    return api


def refs(response):
    return [row["beneficiary_reference"] for row in response.json()["results"]]


@pytest.fixture
def world():
    """Two countries with one district and program each, and a few records."""
    wes = CountryFactory(code="WES", name="Westeros", timezone="UTC")
    ess = CountryFactory(code="ESS", name="Essos", timezone="UTC")
    for country, district, program in [(wes, "WIN", "CASH"), (ess, "MEE", "CASH")]:
        DistrictFactory(country=country, code=district)
        ProgramFactory(country=country, code=program)
    ProgramFactory(country=ess, code="FEED")
    officer = UserFactory(country=ess, username="essos_officer")

    def record(country, ref, **kwargs):
        return OperationalRecordFactory(
            country=country,
            beneficiary_reference=ref,
            district=country.districts.first(),
            program=country.programs.get(code=kwargs.pop("program", "CASH")),
            created_by=officer if country == ess else UserFactory(country=wes),
            **kwargs,
        )

    records = {
        "ess1": record(ess, "ESS-000001", status="registered", registration_date="2026-03-01"),
        "ess2": record(ess, "ESS-000002", status="verified", registration_date="2026-05-01"),
        "ess3": record(
            ess, "ESS-000003", status="verified", registration_date="2026-07-01", program="FEED"
        ),
        "wes1": record(wes, "WES-000001", status="registered", registration_date="2026-04-01"),
    }
    return {"WES": wes, "ESS": ess, "officer": officer, "records": records}


def payload(**overrides):
    data = {"district": "MEE", "program": "CASH", "registration_date": "2026-06-01"}
    data.update(overrides)
    return data


# --- Reading -----------------------------------------------------------------------


class TestScoping:
    def test_anonymous_is_rejected(self, world):
        assert APIClient().get(LIST).status_code == 401
        assert APIClient().post(LIST, payload(), format="json").status_code == 401

    @pytest.mark.parametrize("factory", [UserFactory, CountryAdminFactory])
    def test_country_users_see_only_their_countrys_records(self, world, factory):
        response = client_for(factory(country=world["ESS"])).get(LIST)

        assert response.json()["count"] == 3
        assert all(ref.startswith("ESS-") for ref in refs(response))

    def test_lep_admin_sees_all_records(self, world):
        assert client_for(LEPAdminFactory()).get(LIST).json()["count"] == 4

    def test_other_countrys_record_is_404_like_a_missing_one(self, world):
        api = client_for(world["officer"])

        other = api.get(detail(world["records"]["wes1"]))
        missing = api.get(detail(uuid.uuid4()))

        assert other.status_code == missing.status_code == 404
        assert other.json() == missing.json()

    def test_malformed_id_is_404(self, world):
        assert client_for(world["officer"]).get(f"{LIST}12345/").status_code == 404

    def test_country_filter_cannot_widen_a_country_users_scope(self, world):
        response = client_for(world["officer"]).get(LIST, {"country": "WES"})

        assert response.json()["count"] == 0


class TestRepresentation:
    def test_list_rows_use_the_public_uuid_and_hide_the_database_id(self, world):
        row = client_for(world["officer"]).get(LIST, {"search": "ESS-000001"}).json()["results"][0]

        assert row["id"] == str(world["records"]["ess1"].public_id)
        assert row["country"]["code"] == "ESS"
        assert row["district"] == {"code": "MEE", "name": world["ESS"].districts.first().name}
        assert row["created_by"] == "essos_officer"
        assert "allowed_transitions" not in row

    def test_detail_includes_the_next_allowed_statuses(self, world):
        body = client_for(world["officer"]).get(detail(world["records"]["ess2"])).json()

        assert body["status"] == "verified"
        assert body["allowed_transitions"] == ["enrolled", "rejected"]

    def test_default_order_is_newest_registration_first(self, world):
        assert refs(client_for(world["officer"]).get(LIST)) == [
            "ESS-000003",
            "ESS-000002",
            "ESS-000001",
        ]


class TestFilters:
    @pytest.mark.parametrize(
        ("params", "expected"),
        [
            ({"status": "verified"}, ["ESS-000003", "ESS-000002"]),
            ({"program": "FEED"}, ["ESS-000003"]),
            ({"district": "MEE"}, ["ESS-000003", "ESS-000002", "ESS-000001"]),
            ({"registered_from": "2026-04-15"}, ["ESS-000003", "ESS-000002"]),
            ({"registered_to": "2026-05-01"}, ["ESS-000002", "ESS-000001"]),
            (
                {"registered_from": "2026-04-01", "registered_to": "2026-06-30"},
                ["ESS-000002"],
            ),
            ({"search": "ess-00000"}, ["ESS-000003", "ESS-000002", "ESS-000001"]),
            ({"search": "000002"}, []),  # prefix match, not "contains"
            ({"ordering": "beneficiary_reference"}, ["ESS-000001", "ESS-000002", "ESS-000003"]),
            ({"ordering": "-beneficiary_reference"}, ["ESS-000003", "ESS-000002", "ESS-000001"]),
        ],
    )
    def test_filters(self, world, params, expected):
        assert refs(client_for(world["officer"]).get(LIST, params)) == expected

    def test_ordering_by_status(self, world):
        rows = client_for(world["officer"]).get(LIST, {"ordering": "status"}).json()["results"]

        assert [row["status"] for row in rows] == ["registered", "verified", "verified"]

    def test_lep_admin_can_filter_by_country(self, world):
        assert refs(client_for(LEPAdminFactory()).get(LIST, {"country": "WES"})) == ["WES-000001"]

    @pytest.mark.parametrize(
        "params", [{"registered_from": "not-a-date"}, {"ordering": "password"}]
    )
    def test_invalid_filter_values_are_400(self, world, params):
        response = client_for(world["officer"]).get(LIST, params)

        assert response.status_code == 400
        assert response.json()["error"]["code"] == "validation_error"
        assert set(params) <= set(response.json()["error"]["details"])

    def test_invalid_page_size_falls_back_to_the_default(self, world):
        assert client_for(world["officer"]).get(LIST, {"page_size": "abc"}).status_code == 200

    def test_pagination(self, world):
        response = client_for(world["officer"]).get(LIST, {"page_size": 2})

        assert response.json()["count"] == 3
        assert len(response.json()["results"]) == 2
        assert "page=2" in response.json()["next"]


class TestQueryCount:
    def test_list_query_count_does_not_grow_with_rows(self, world, django_assert_num_queries):
        OperationalRecordFactory.create_batch(15, country=world["ESS"])
        api = client_for(LEPAdminFactory())

        with django_assert_num_queries(2):  # count + one page with joined relations
            api.get(LIST)


# --- Creating ------------------------------------------------------------------------


class TestCreate:
    def test_officer_creates_in_own_country_with_generated_reference(self, world):
        response = client_for(world["officer"]).post(LIST, payload(), format="json")

        assert response.status_code == 201
        body = response.json()
        assert body["beneficiary_reference"] == "ESS-000004"
        assert body["status"] == "registered"
        assert body["country"]["code"] == "ESS"
        assert body["created_by"] == "essos_officer"
        assert response["Location"] == detail(body["id"])

    def test_country_in_body_is_ignored_for_country_users(self, world):
        response = client_for(world["officer"]).post(LIST, payload(country="WES"), format="json")

        assert response.status_code == 201
        assert response.json()["country"]["code"] == "ESS"
        assert world["WES"].records.count() == 1

    def test_hand_typed_reference_is_validated_and_kept(self, world):
        api = client_for(world["officer"])

        ok = api.post(LIST, payload(beneficiary_reference="ESS-000500"), format="json")
        duplicate = api.post(LIST, payload(beneficiary_reference="ESS-000500"), format="json")
        wrong = api.post(LIST, payload(beneficiary_reference="ABC-1"), format="json")

        assert ok.status_code == 201 and ok.json()["beneficiary_reference"] == "ESS-000500"
        assert "already exists" in duplicate.json()["error"]["details"]["beneficiary_reference"][0]
        assert "e.g. ESS-" in wrong.json()["error"]["details"]["beneficiary_reference"][0]

    def test_lep_admin_must_choose_a_country(self, world):
        api = client_for(LEPAdminFactory())

        missing = api.post(LIST, payload(), format="json")
        unknown = api.post(LIST, payload(country="XXX"), format="json")
        chosen = api.post(LIST, payload(country="ess"), format="json")

        assert missing.status_code == 400 and "country" in missing.json()["error"]["details"]
        assert unknown.status_code == 400
        assert "Unknown country 'XXX'" in unknown.json()["error"]["details"]["country"][0]
        assert chosen.status_code == 201 and chosen.json()["country"]["code"] == "ESS"

    def test_all_rule_violations_are_reported_together(self, world):
        CountryConfigurationFactory(
            country=world["ESS"],
            extra_fields=["household_size"],
            required_fields=["household_size"],
        )
        future = (datetime.date.today() + datetime.timedelta(days=30)).isoformat()

        response = client_for(world["officer"]).post(
            LIST,
            payload(district="WIN", program="NOPE", registration_date=future, extra_data={}),
            format="json",
        )

        assert response.status_code == 400
        error = response.json()["error"]
        assert error["code"] == "validation_error"
        assert set(error["details"]) == {"district", "program", "registration_date", "extra_data"}

    def test_extra_fields_are_validated_and_stored(self, world):
        CountryConfigurationFactory(
            country=world["ESS"],
            extra_fields=["household_size"],
            required_fields=["household_size"],
        )
        api = client_for(world["officer"])

        bad = api.post(LIST, payload(extra_data={"household_size": 99}), format="json")
        good = api.post(LIST, payload(extra_data={"household_size": 4}), format="json")

        assert "household_size: must be at most 50." in bad.json()["error"]["details"]["extra_data"]
        assert good.status_code == 201
        assert good.json()["extra_data"] == {"household_size": 4}

    @pytest.mark.parametrize("field", ["status", "created_by", "id", "rules_version"])
    def test_fields_the_client_may_not_set_are_rejected(self, world, field):
        response = client_for(world["officer"]).post(
            LIST, payload(**{field: "enrolled"}), format="json"
        )

        assert response.status_code == 400
        assert response.json()["error"]["details"] == {field: ["This field cannot be set here."]}

    def test_required_fields_and_types(self, world):
        response = client_for(world["officer"]).post(
            LIST, {"registration_date": "yesterday", "extra_data": "x"}, format="json"
        )

        details = response.json()["error"]["details"]
        assert {"district", "program", "registration_date", "extra_data"} <= set(details)


# --- Changing status ----------------------------------------------------------------


class TestStatusChange:
    def test_allowed_transition(self, world):
        record = world["records"]["ess1"]

        response = client_for(world["officer"]).patch(
            detail(record), {"status": "verified"}, format="json"
        )

        assert response.status_code == 200
        assert response.json()["status"] == "verified"
        assert response.json()["allowed_transitions"] == ["enrolled", "rejected"]
        record.refresh_from_db()
        assert record.status == "verified"

    def test_disallowed_transition_explains_what_is_allowed(self, world):
        response = client_for(world["officer"]).patch(
            detail(world["records"]["ess1"]), {"status": "exited"}, format="json"
        )

        assert response.status_code == 400
        assert response.json()["error"] == {
            "code": "invalid_transition",
            "message": "Transition registered → exited is not allowed in Essos.",
            "details": {"from": "registered", "to": "exited", "allowed": ["verified", "rejected"]},
        }

    @pytest.mark.parametrize(
        "body", [{"district": "MEE"}, {"status": "verified", "beneficiary_reference": "X"}, {}]
    )
    def test_only_status_can_be_patched(self, world, body):
        response = client_for(world["officer"]).patch(
            detail(world["records"]["ess1"]), body, format="json"
        )

        assert response.status_code == 400
        world["records"]["ess1"].refresh_from_db()
        assert world["records"]["ess1"].status == "registered"

    def test_other_countrys_record_cannot_be_changed(self, world):
        record = world["records"]["wes1"]

        response = client_for(world["officer"]).patch(
            detail(record), {"status": "verified"}, format="json"
        )

        assert response.status_code == 404
        record.refresh_from_db()
        assert record.status == "registered"

    @pytest.mark.parametrize("method", ["put", "delete"])
    def test_records_are_never_replaced_or_deleted(self, world, method):
        record = world["records"]["ess1"]

        response = getattr(client_for(LEPAdminFactory()), method)(detail(record), {}, format="json")

        assert response.status_code == 405
        assert OperationalRecord.objects.filter(pk=record.pk).exists()
