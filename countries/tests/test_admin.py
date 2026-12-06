import pytest
from django.urls import reverse

from accounts.tests.factories import LEPAdminFactory
from countries.models import Country
from countries.tests.factories import CountryConfigurationFactory, DistrictFactory, ProgramFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin_client(client):
    client.force_login(LEPAdminFactory(is_staff=True, is_superuser=True))
    return client


@pytest.mark.parametrize(
    "url_name",
    [
        "admin:countries_country_changelist",
        "admin:countries_country_add",
        "admin:countries_countryconfiguration_changelist",
        "admin:countries_district_changelist",
        "admin:countries_program_changelist",
    ],
)
def test_admin_pages_load(admin_client, url_name):
    assert admin_client.get(reverse(url_name)).status_code == 200


def test_country_change_page_shows_inlines(admin_client):
    config = CountryConfigurationFactory()
    DistrictFactory(country=config.country)
    ProgramFactory(country=config.country)

    response = admin_client.get(reverse("admin:countries_country_change", args=[config.country.pk]))

    assert response.status_code == 200
    assert b"District" in response.content
    assert b"Program" in response.content


def test_configuration_page_shows_choices_and_effective_rules(admin_client):
    config = CountryConfigurationFactory(workflow="with_review", extra_fields=["village"])

    response = admin_client.get(
        reverse("admin:countries_countryconfiguration_change", args=[config.pk])
    )

    content = response.content.decode()
    assert response.status_code == 200
    assert "With review step" in content
    assert 'type="checkbox"' in content
    assert "pending_review" in content  # effective rules shown


def test_configuration_cannot_be_added_outside_the_country_page(admin_client):
    response = admin_client.get(reverse("admin:countries_countryconfiguration_add"))

    assert response.status_code == 403


def test_new_country_page_has_no_free_form_json(admin_client):
    response = admin_client.get(reverse("admin:countries_country_add"))

    content = response.content.decode()
    assert 'type="radio"' in content
    assert 'type="checkbox"' in content
    assert "<textarea" not in content
    assert "Current rules" not in content


def country_form_data(**config):
    data = {
        "code": "ULT",
        "name": "Ulthos",
        "is_active": "on",
        "timezone": "Africa/Nairobi",
        "currency": "ULD",
        "configuration-TOTAL_FORMS": "1",
        "configuration-INITIAL_FORMS": "0",
        "configuration-0-workflow": "standard",
        "configuration-0-reference_prefix": "",
        "configuration-0-reference_digits": "6",
        "districts-TOTAL_FORMS": "0",
        "districts-INITIAL_FORMS": "0",
        "programs-TOTAL_FORMS": "0",
        "programs-INITIAL_FORMS": "0",
    }
    data.update({f"configuration-0-{key}": value for key, value in config.items()})
    return data


def test_country_created_with_choices_from_country_page(admin_client):
    data = country_form_data(
        workflow="with_review",
        reference_digits="8",
        extra_fields=["household_size", "village"],
        required_fields=["household_size"],
    )

    response = admin_client.post(reverse("admin:countries_country_add"), data)

    assert response.status_code == 302
    rules = Country.objects.get(code="ULT").get_rules()
    assert "pending_review" in rules.statuses
    assert rules.matches_reference("ULT-00000001")
    assert rules.extra_fields["household_size"].required is True
    assert rules.extra_fields["village"].required is False


@pytest.mark.parametrize(
    ("config", "message"),
    [
        ({"required_fields": ["household_size"]}, "Only selected extra fields can be required"),
        ({"reference_digits": "20"}, "less than or equal to 12"),
        ({"workflow": "made_up"}, "Select a valid choice"),
        ({"extra_fields": ["favourite_colour"]}, "Select a valid choice"),
    ],
)
def test_invalid_choices_show_form_errors_and_save_nothing(admin_client, config, message):
    url = reverse("admin:countries_country_add")

    response = admin_client.post(url, country_form_data(**config))

    assert response.status_code == 200
    assert message in response.content.decode()
    assert not Country.objects.filter(code="ULT").exists()
