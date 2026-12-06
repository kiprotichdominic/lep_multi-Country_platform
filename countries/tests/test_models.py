import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db.models import ProtectedError

from accounts.tests.factories import UserFactory
from countries.tests.factories import (
    CountryConfigurationFactory,
    CountryFactory,
    DistrictFactory,
    ProgramFactory,
)

pytestmark = pytest.mark.django_db


def test_str_shows_name_and_code():
    country = CountryFactory(name="Westeros", code="WES")

    assert str(country) == "Westeros (WES)"


def test_code_is_unique():
    CountryFactory(code="WES")

    with pytest.raises(IntegrityError):
        CountryFactory(code="WES")


def test_name_is_unique():
    CountryFactory(name="Essos")

    with pytest.raises(IntegrityError):
        CountryFactory(name="Essos")


@pytest.mark.parametrize("code", ["we", "WEST", "w3s", "wes"])
def test_code_must_be_three_uppercase_letters(code):
    country = CountryFactory.build(code=code)

    with pytest.raises(ValidationError) as exc:
        country.full_clean()

    assert "code" in exc.value.message_dict


def test_timezone_must_be_valid_iana_name():
    country = CountryFactory.build(timezone="Mars/Olympus_Mons")

    with pytest.raises(ValidationError) as exc:
        country.full_clean()

    assert "timezone" in exc.value.message_dict


def test_valid_country_passes_validation():
    country = CountryFactory.build(code="ULT", timezone="Africa/Nairobi", currency="KES")

    country.full_clean()


def test_country_with_users_cannot_be_deleted():
    user = UserFactory()

    with pytest.raises(ProtectedError):
        user.country.delete()


class TestCountryRules:
    def test_country_without_configuration_uses_defaults(self):
        country = CountryFactory(code="WES")

        rules = country.get_rules()

        assert rules.initial_status == "registered"
        assert rules.matches_reference("WES-000001")
        assert rules.extra_fields == {}

    def test_country_rules_reflect_configuration_choices(self):
        config = CountryConfigurationFactory(
            country__code="ULT",
            workflow="with_review",
            reference_prefix="UL",
            reference_digits=8,
            extra_fields=["household_size"],
            required_fields=["household_size"],
        )

        rules = config.country.get_rules()

        assert "pending_review" in rules.statuses
        assert rules.matches_reference("UL-00000001")
        assert not rules.matches_reference("ULT-000001")
        assert rules.extra_fields["household_size"].required is True


class TestCountryConfiguration:
    def test_defaults(self):
        config = CountryConfigurationFactory(country__code="ESS")

        assert (config.workflow, config.reference_digits, config.version) == ("standard", 6, 1)
        assert config.reference_example() == "ESS-000001"

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"workflow": "made_up"},
            {"reference_digits": 2},
            {"reference_digits": 20},
            {"extra_fields": ["favourite_colour"]},
            {"extra_fields": [], "required_fields": ["household_size"]},
        ],
    )
    def test_invalid_choices_cannot_be_saved(self, kwargs):
        with pytest.raises(ValidationError):
            CountryConfigurationFactory(**kwargs)

    @pytest.mark.parametrize("prefix", ["u", "ul-1", "toolongprefix"])
    def test_reference_prefix_format_is_validated(self, prefix):
        config = CountryConfigurationFactory.build(
            country=CountryFactory(), reference_prefix=prefix
        )

        with pytest.raises(ValidationError) as exc:
            config.full_clean()

        assert "reference_prefix" in exc.value.message_dict

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("workflow", "with_review"),
            ("reference_prefix", "XY"),
            ("reference_digits", 8),
            ("extra_fields", ["village"]),
        ],
    )
    def test_version_increments_when_any_choice_changes(self, field, value):
        config = CountryConfigurationFactory()

        setattr(config, field, value)
        config.save()

        config.refresh_from_db()
        assert config.version == 2

    def test_version_unchanged_when_nothing_changes(self):
        config = CountryConfigurationFactory()

        config.save()

        config.refresh_from_db()
        assert config.version == 1

    def test_one_configuration_per_country(self):
        config = CountryConfigurationFactory()

        with pytest.raises(IntegrityError):
            CountryConfigurationFactory(country=config.country)


@pytest.mark.parametrize("factory_class", [DistrictFactory, ProgramFactory])
class TestReferenceData:
    def test_code_is_unique_within_a_country(self, factory_class):
        item = factory_class(code="MEE")

        with pytest.raises(IntegrityError):
            factory_class(country=item.country, code="MEE")

    def test_same_code_allowed_in_different_countries(self, factory_class):
        factory_class(code="CASH")

        factory_class(code="CASH")  # different country via SubFactory

    def test_name_is_unique_within_a_country(self, factory_class):
        item = factory_class(name="Meereen")

        with pytest.raises(IntegrityError):
            factory_class(country=item.country, name="Meereen")

    @pytest.mark.parametrize("code", ["m", "mee", "MEE-1", "TOOLONGCODE1"])
    def test_code_format_is_validated(self, factory_class, code):
        item = factory_class.build(country=CountryFactory(), code=code)

        with pytest.raises(ValidationError) as exc:
            item.full_clean()

        assert "code" in exc.value.message_dict

    def test_country_with_reference_data_cannot_be_deleted(self, factory_class):
        item = factory_class()

        with pytest.raises(ProtectedError):
            item.country.delete()

    def test_reverse_relation_names(self, factory_class):
        item = factory_class()

        related_name = "districts" if factory_class is DistrictFactory else "programs"
        assert list(getattr(item.country, related_name).all()) == [item]
