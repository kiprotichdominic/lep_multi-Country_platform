import pytest
from django.urls import reverse

from accounts.tests.factories import LEPAdminFactory
from countries.tests.factories import CountryConfigurationFactory, CountryFactory
from records.tests.factories import OperationalRecordFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin_client(client):
    client.force_login(LEPAdminFactory(is_staff=True, is_superuser=True))
    return client


def change_url(record):
    return reverse("admin:records_operationalrecord_change", args=[record.pk])


def change_data(record, **overrides):
    data = {
        "beneficiary_reference": record.beneficiary_reference,
        "district": record.district.pk,
        "program": record.program.pk,
        "registration_date": record.registration_date.isoformat(),
        "extra_data": "{}",
        "status": record.status,
    }
    data.update(overrides)
    return data


def test_record_admin_pages_load(admin_client):
    record = OperationalRecordFactory()

    for url in [
        reverse("admin:records_operationalrecord_changelist"),
        reverse("admin:records_operationalrecord_add"),
        change_url(record),
    ]:
        assert admin_client.get(url).status_code == 200


class TestCreate:
    def test_add_form_has_no_status_field(self, admin_client):
        response = admin_client.get(reverse("admin:records_operationalrecord_add"))

        assert 'name="status"' not in response.content.decode()

    def test_new_record_gets_initial_status_creator_and_rules_version(self, admin_client):
        template = OperationalRecordFactory()
        CountryConfigurationFactory(country=template.country, reference_digits=8)  # version 1
        config = template.country.configuration
        config.reference_digits = 7
        config.save()  # version 2
        data = {
            "country": template.country.pk,
            "beneficiary_reference": f"{template.country.code}-0000001",
            "district": template.district.pk,
            "program": template.program.pk,
            "registration_date": "2026-12-01",
            "extra_data": "{}",
            "status": "enrolled",  # forged: must be ignored on create
        }

        response = admin_client.post(reverse("admin:records_operationalrecord_add"), data)

        assert response.status_code == 302
        record = template.country.records.get(
            beneficiary_reference=f"{template.country.code}-0000001"
        )
        assert record.status == "registered"
        assert record.created_by.is_lep_admin
        assert record.rules_version == 2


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


def test_country_cannot_be_changed_after_creation(admin_client):
    record = OperationalRecordFactory()
    other = CountryFactory()

    admin_client.post(change_url(record), change_data(record, country=other.pk))

    record.refresh_from_db()
    assert record.country != other


class TestServiceRulesInAdmin:
    """The admin validates through the record service, so country rules apply here too."""

    def add(self, admin_client, template, **overrides):
        data = {
            "country": template.country.pk,
            "district": template.district.pk,
            "program": template.program.pk,
            "registration_date": "2026-01-01",
            "extra_data": "{}",
        }
        data.update(overrides)
        return admin_client.post(reverse("admin:records_operationalrecord_add"), data)

    def test_wrong_reference_format_is_shown_when_editing(self, admin_client):
        record = OperationalRecordFactory()

        response = admin_client.post(
            change_url(record), change_data(record, beneficiary_reference="WRONG-1")
        )

        assert response.status_code == 200
        assert "reference format, e.g." in response.content.decode()

    def test_missing_required_extra_field_is_shown(self, admin_client):
        template = OperationalRecordFactory()
        CountryConfigurationFactory(
            country=template.country,
            extra_fields=["household_size"],
            required_fields=["household_size"],
        )

        response = self.add(admin_client, template)

        assert response.status_code == 200
        assert "household_size: this field is required." in response.content.decode()

    def test_district_from_another_country_is_rejected(self, admin_client):
        template = OperationalRecordFactory()
        foreign = OperationalRecordFactory()

        response = self.add(admin_client, template, district=foreign.district.pk)

        assert response.status_code == 200
        assert "District does not belong to the record" in response.content.decode()
        assert template.country.records.count() == 1  # nothing new saved

    def test_editing_details_is_validated_too(self, admin_client):
        record = OperationalRecordFactory()

        response = admin_client.post(
            change_url(record), change_data(record, registration_date="2999-01-01")
        )

        assert response.status_code == 200
        assert "cannot be in the future" in response.content.decode()


class TestGeneratedReferenceInAdmin:
    def test_add_form_has_no_reference_field(self, admin_client):
        content = admin_client.get(reverse("admin:records_operationalrecord_add")).content

        assert b'name="beneficiary_reference"' not in content

    def test_reference_is_generated_and_posted_value_ignored(self, admin_client):
        template = OperationalRecordFactory(
            country=CountryFactory(code="ESS"), beneficiary_reference="ESS-000041"
        )
        data = {
            "country": template.country.pk,
            "beneficiary_reference": "ESS-999999",  # forged: no such field on add
            "district": template.district.pk,
            "program": template.program.pk,
            "registration_date": "2026-01-01",
            "extra_data": "{}",
        }

        response = admin_client.post(reverse("admin:records_operationalrecord_add"), data)

        assert response.status_code == 302
        assert template.country.records.filter(beneficiary_reference="ESS-000042").exists()

    def test_reference_stays_required_when_editing(self, admin_client):
        record = OperationalRecordFactory()

        response = admin_client.post(
            change_url(record), change_data(record, beneficiary_reference="")
        )

        assert response.status_code == 200
        record.refresh_from_db()
        assert record.beneficiary_reference
