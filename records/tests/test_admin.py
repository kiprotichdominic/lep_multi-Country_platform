import pytest
from django.urls import reverse

from accounts.tests.factories import LEPAdminFactory
from countries.tests.factories import CountryConfigurationFactory, CountryFactory
from records.tests.factories import OperationalRecordFactory

pytestmark = pytest.mark.django_db

ADD_URL = "admin:records_operationalrecord_add"


@pytest.fixture
def admin_client(client):
    client.force_login(LEPAdminFactory(is_staff=True, is_superuser=True))
    return client


def add_url(country=None):
    url = reverse(ADD_URL)
    return f"{url}?country={country.pk}" if country else url


def change_url(record):
    return reverse("admin:records_operationalrecord_change", args=[record.pk])


def add_data(template, **overrides):
    data = {
        "district": template.district.pk,
        "program": template.program.pk,
        "registration_date": "2026-01-01",
    }
    data.update(overrides)
    return data


def change_data(record, **overrides):
    data = {
        "beneficiary_reference": record.beneficiary_reference,
        "district": record.district.pk,
        "program": record.program.pk,
        "registration_date": record.registration_date.isoformat(),
        "status": record.status,
    }
    data.update(overrides)
    return data


@pytest.fixture
def household_country():
    """A country collecting household size (required), village and two optional fields."""
    template = OperationalRecordFactory(country=CountryFactory(code="ULT"))
    CountryConfigurationFactory(
        country=template.country,
        extra_fields=["household_size", "village", "head_of_household", "date_of_birth"],
        required_fields=["household_size"],
    )
    return template


def test_record_admin_pages_load(admin_client):
    record = OperationalRecordFactory()

    for url in [
        reverse("admin:records_operationalrecord_changelist"),
        add_url(),
        add_url(record.country),
        change_url(record),
    ]:
        assert admin_client.get(url).status_code == 200


class TestChooseCountryFirst:
    def test_add_without_country_lists_active_countries(self, admin_client):
        active = CountryFactory(name="Essos")
        CountryFactory(name="Retired", is_active=False)

        content = admin_client.get(add_url()).content.decode()

        assert "choose a country" in content
        assert f'href="?country={active.pk}"' in content
        assert "Retired" not in content
        assert 'name="district"' not in content  # no form yet

    def test_unknown_country_shows_the_chooser_again(self, admin_client):
        content = admin_client.get(f"{reverse(ADD_URL)}?country=99999").content.decode()

        assert "choose a country" in content

    def test_form_only_offers_the_chosen_countrys_districts_and_programs(self, admin_client):
        mine, other = OperationalRecordFactory(), OperationalRecordFactory()

        content = admin_client.get(add_url(mine.country)).content.decode()

        assert mine.district.name in content
        assert other.district.name not in content
        assert other.program.name not in content


class TestCreate:
    def test_add_form_has_no_status_reference_or_json_field(self, admin_client):
        record = OperationalRecordFactory()

        content = admin_client.get(add_url(record.country)).content.decode()

        assert 'name="status"' not in content
        assert 'name="beneficiary_reference"' not in content
        assert 'name="extra_data"' not in content

    def test_new_record_gets_initial_status_creator_reference_and_rules_version(self, admin_client):
        template = OperationalRecordFactory(
            country=CountryFactory(code="ESS"), beneficiary_reference="ESS-000041"
        )
        CountryConfigurationFactory(country=template.country)
        config = template.country.configuration
        config.workflow = "with_review"
        config.save()  # version 2
        data = add_data(template, status="enrolled", beneficiary_reference="ESS-999999")

        response = admin_client.post(add_url(template.country), data)  # forged extras ignored

        assert response.status_code == 302
        record = template.country.records.get(beneficiary_reference="ESS-000042")
        assert record.status == "registered"
        assert record.created_by.is_lep_admin
        assert record.rules_version == 2

    def test_country_cannot_be_swapped_in_the_post(self, admin_client):
        template, other = OperationalRecordFactory(), OperationalRecordFactory()

        admin_client.post(add_url(template.country), add_data(template, country=other.country.pk))

        assert template.country.records.count() == 2
        assert other.country.records.count() == 1


class TestExtraFieldsAsFormFields:
    def test_add_form_shows_one_typed_input_per_selected_field(
        self, admin_client, household_country
    ):
        content = admin_client.get(add_url(household_country.country)).content.decode()

        assert 'name="extra__household_size"' in content
        assert 'type="number"' in content
        assert 'name="extra__village"' in content
        assert 'name="extra__date_of_birth"' in content and 'type="date"' in content
        assert 'name="extra__head_of_household"' in content and ">Yes<" in content
        assert 'name="extra__national_id"' not in content  # not selected by this country

    def test_values_are_saved_as_typed_json(self, admin_client, household_country):
        data = add_data(
            household_country,
            extra__household_size="4",
            extra__village="Hilltop",
            extra__head_of_household="false",
            extra__date_of_birth="1990-04-12",
        )

        response = admin_client.post(add_url(household_country.country), data)

        assert response.status_code == 302
        record = household_country.country.records.latest("id")
        assert record.extra_data == {
            "household_size": 4,
            "village": "Hilltop",
            "head_of_household": False,
            "date_of_birth": "1990-04-12",
        }

    def test_blank_optional_fields_are_left_out(self, admin_client, household_country):
        data = add_data(household_country, extra__household_size="2", extra__village="")

        admin_client.post(add_url(household_country.country), data)

        assert household_country.country.records.latest("id").extra_data == {"household_size": 2}

    @pytest.mark.parametrize(
        ("value", "message"),
        [("", "This field is required."), ("0", "greater than or equal to 1"), ("51", "50")],
    )
    def test_invalid_values_are_shown_on_the_field(
        self, admin_client, household_country, value, message
    ):
        data = add_data(household_country, extra__household_size=value)

        response = admin_client.post(add_url(household_country.country), data)

        assert response.status_code == 200
        assert message in response.content.decode()
        assert household_country.country.records.count() == 1

    def test_edit_form_is_prefilled_and_saves_changes(self, admin_client, household_country):
        record = OperationalRecordFactory(
            country=household_country.country,
            extra_data={"household_size": 3, "head_of_household": True},
        )

        content = admin_client.get(change_url(record)).content.decode()
        assert 'name="extra__household_size" value="3"' in content
        assert '<option value="true" selected>Yes</option>' in content
        assert 'name="extra_data"' not in content

        response = admin_client.post(
            change_url(record), change_data(record, extra__household_size="6")
        )

        assert response.status_code == 302
        record.refresh_from_db()
        assert record.extra_data == {"household_size": 6}


class TestStatusDropdown:
    def test_dropdown_offers_current_status_and_allowed_next_steps_only(self, admin_client):
        record = OperationalRecordFactory(status="verified")

        content = admin_client.get(change_url(record)).content.decode()

        assert '<select name="status"' in content
        assert "Verified (current)" in content
        assert ">Enrolled<" in content
        assert ">Rejected<" in content
        assert ">Exited<" not in content  # not reachable from verified
        assert ">Registered<" not in content

    def test_dropdown_follows_the_countrys_workflow(self, admin_client):
        country = CountryFactory()
        CountryConfigurationFactory(country=country, workflow="with_review")
        record = OperationalRecordFactory(country=country, status="registered")

        content = admin_client.get(change_url(record)).content.decode()

        assert ">Pending review<" in content
        assert ">Verified<" not in content  # review step cannot be skipped

    def test_final_status_offers_no_moves(self, admin_client):
        record = OperationalRecordFactory(status="exited")

        content = admin_client.get(change_url(record)).content.decode()

        assert "No further status changes are available" in content

    def test_allowed_transition_is_saved(self, admin_client):
        record = OperationalRecordFactory(status="verified")

        response = admin_client.post(change_url(record), change_data(record, status="enrolled"))

        assert response.status_code == 302
        record.refresh_from_db()
        assert record.status == "enrolled"

    def test_disallowed_transition_is_rejected(self, admin_client):
        record = OperationalRecordFactory(status="registered")

        response = admin_client.post(change_url(record), change_data(record, status="exited"))

        assert response.status_code == 200
        assert "Select a valid choice" in response.content.decode()
        record.refresh_from_db()
        assert record.status == "registered"


class TestServiceRulesInAdmin:
    """The admin validates through the record service, so country rules apply here too."""

    def test_country_cannot_be_changed_after_creation(self, admin_client):
        record = OperationalRecordFactory()
        other = CountryFactory()

        admin_client.post(change_url(record), change_data(record, country=other.pk))

        record.refresh_from_db()
        assert record.country != other

    def test_wrong_reference_format_is_shown_when_editing(self, admin_client):
        record = OperationalRecordFactory()

        response = admin_client.post(
            change_url(record), change_data(record, beneficiary_reference="WRONG-1")
        )

        assert response.status_code == 200
        assert "reference format, e.g." in response.content.decode()

    def test_district_from_another_country_is_not_a_valid_choice(self, admin_client):
        template, foreign = OperationalRecordFactory(), OperationalRecordFactory()

        response = admin_client.post(
            add_url(template.country), add_data(template, district=foreign.district.pk)
        )

        assert response.status_code == 200
        assert "Select a valid choice" in response.content.decode()
        assert template.country.records.count() == 1

    def test_editing_details_is_validated_too(self, admin_client):
        record = OperationalRecordFactory()

        response = admin_client.post(
            change_url(record), change_data(record, registration_date="2999-01-01")
        )

        assert response.status_code == 200
        assert "cannot be in the future" in response.content.decode()

    def test_reference_stays_required_when_editing(self, admin_client):
        record = OperationalRecordFactory()

        response = admin_client.post(
            change_url(record), change_data(record, beneficiary_reference="")
        )

        assert response.status_code == 200
        record.refresh_from_db()
        assert record.beneficiary_reference
