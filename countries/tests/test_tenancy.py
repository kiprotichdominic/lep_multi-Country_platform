"""Isolation matrix: every tenant-scoped model x every kind of user.

Two countries with a full set of data each. A country user must see exactly
their own country's rows, an LEP Admin everything, and anyone unclassifiable
nothing at all (fail closed).
"""

from dataclasses import dataclass

import pytest
from django.contrib.auth.models import AnonymousUser

from accounts.models import Role, User
from accounts.tests.factories import CountryAdminFactory, LEPAdminFactory, UserFactory
from countries.models import Country, CountryConfiguration, District, Program
from countries.tenancy import can_access_country, sees_all_countries, visible_country_id
from countries.tests.factories import (
    CountryConfigurationFactory,
    CountryFactory,
    DistrictFactory,
    ProgramFactory,
)
from records.models import OperationalRecord
from records.tests.factories import OperationalRecordFactory

pytestmark = pytest.mark.django_db

SCOPED_MODELS = [Country, CountryConfiguration, District, Program, OperationalRecord, User]


@dataclass
class CountryData:
    country: Country
    officer: User
    admin: User


def build_country(code: str, name: str) -> CountryData:
    country = CountryFactory(code=code, name=name)
    CountryConfigurationFactory(country=country)
    DistrictFactory(country=country)
    ProgramFactory(country=country)
    officer = UserFactory(country=country)
    admin = CountryAdminFactory(country=country)
    OperationalRecordFactory.create_batch(2, country=country, created_by=officer)
    return CountryData(country, officer, admin)


@pytest.fixture
def world():
    return {
        "WES": build_country("WES", "Westeros"),
        "ESS": build_country("ESS", "Essos"),
        "lep_admin": LEPAdminFactory(),
    }


def country_ids_of(queryset) -> set[int]:
    """The set of countries the visible rows belong to (None for LEP Admin users)."""
    model = queryset.model
    if model is Country:
        return set(queryset.values_list("pk", flat=True))
    return set(queryset.values_list("country_id", flat=True))


class TestCountryUsersSeeOnlyTheirCountry:
    @pytest.mark.parametrize("model", SCOPED_MODELS, ids=lambda m: m.__name__)
    @pytest.mark.parametrize("who", ["officer", "admin"])
    @pytest.mark.parametrize("code", ["WES", "ESS"])
    def test_rows_are_limited_to_own_country(self, world, model, who, code):
        user = getattr(world[code], who)
        own_id = world[code].country.pk

        visible = model.objects.for_user(user)

        assert visible.exists()
        assert country_ids_of(visible) == {own_id}

    @pytest.mark.parametrize("model", SCOPED_MODELS, ids=lambda m: m.__name__)
    def test_nothing_from_the_other_country_leaks(self, world, model):
        westeros_officer = world["WES"].officer
        essos = world["ESS"].country

        visible = model.objects.for_user(westeros_officer)

        assert not visible.for_country(essos).exists()


class TestLEPAdminSeesEverything:
    @pytest.mark.parametrize("model", SCOPED_MODELS, ids=lambda m: m.__name__)
    def test_all_rows_are_visible(self, world, model):
        visible = model.objects.for_user(world["lep_admin"])

        assert visible.count() == model.objects.count()

    def test_lep_admin_can_drill_into_one_country(self, world):
        essos = world["ESS"].country

        records = OperationalRecord.objects.for_user(world["lep_admin"]).for_country(essos)

        assert records.count() == 2
        assert country_ids_of(records) == {essos.pk}


class TestFailClosed:
    """Anything that is not clearly an LEP Admin or a country user sees nothing."""

    @pytest.mark.parametrize("model", SCOPED_MODELS, ids=lambda m: m.__name__)
    def test_anonymous_user_sees_nothing(self, world, model):
        assert not model.objects.for_user(AnonymousUser()).exists()

    @pytest.mark.parametrize("model", SCOPED_MODELS, ids=lambda m: m.__name__)
    def test_none_sees_nothing(self, world, model):
        assert not model.objects.for_user(None).exists()

    @pytest.mark.parametrize("who", ["officer", "admin"])
    def test_inactive_country_user_sees_nothing(self, world, who):
        user = getattr(world["WES"], who)
        user.is_active = False

        assert not OperationalRecord.objects.for_user(user).exists()

    def test_inactive_lep_admin_sees_nothing(self, world):
        admin = world["lep_admin"]
        admin.is_active = False

        assert not OperationalRecord.objects.for_user(admin).exists()

    def test_country_role_without_country_sees_nothing(self, world):
        # Cannot exist in the database (CheckConstraint), but scoping must not
        # depend on that: an unsaved or corrupted user still gets nothing.
        user = User(role=Role.COUNTRY_OFFICER, country=None, is_active=True)

        assert not OperationalRecord.objects.for_user(user).exists()

    def test_unknown_role_sees_nothing(self, world):
        user = User(role="AUDITOR", country=world["WES"].country, is_active=True)

        assert not OperationalRecord.objects.for_user(user).exists()

    def test_superuser_flag_alone_grants_no_data_access(self, world):
        officer = world["WES"].officer
        officer.is_superuser = True

        visible = OperationalRecord.objects.for_user(officer)

        assert country_ids_of(visible) == {world["WES"].country.pk}


class TestChaining:
    def test_for_user_can_follow_other_filters(self, world):
        officer = world["WES"].officer

        visible = OperationalRecord.objects.filter(status="registered").for_user(officer)

        assert country_ids_of(visible) == {world["WES"].country.pk}

    def test_filters_after_for_user_cannot_widen_the_scope(self, world):
        officer = world["WES"].officer
        essos = world["ESS"].country

        # A client-supplied ?country=ESS filter applied after scoping finds nothing.
        visible = OperationalRecord.objects.for_user(officer).filter(country=essos)

        assert not visible.exists()

    def test_related_managers_still_work(self, world):
        westeros = world["WES"].country

        assert westeros.records.for_user(world["WES"].officer).count() == 2
        assert not westeros.records.for_user(world["ESS"].officer).exists()


class TestHelpers:
    def test_can_access_country(self, world):
        westeros, essos = world["WES"].country, world["ESS"].country
        officer = world["WES"].officer

        assert can_access_country(officer, westeros)
        assert can_access_country(officer, westeros.pk)
        assert not can_access_country(officer, essos)
        assert can_access_country(world["lep_admin"], essos)
        assert not can_access_country(AnonymousUser(), westeros)

    def test_visible_country_id_and_sees_all_countries(self, world):
        officer = world["WES"].officer

        assert visible_country_id(officer) == world["WES"].country.pk
        assert visible_country_id(world["lep_admin"]) is None
        assert sees_all_countries(world["lep_admin"])
        assert not sees_all_countries(officer)
        assert not sees_all_countries(AnonymousUser())
