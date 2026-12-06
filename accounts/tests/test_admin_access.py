"""The Django admin is for LEP Administrators only, and is country-scoped anyway."""

import pytest
from django.contrib import admin
from django.test import RequestFactory
from django.urls import reverse

from accounts.models import User
from accounts.tests.factories import CountryAdminFactory, LEPAdminFactory, UserFactory
from countries.admin_scoping import TenantScopedAdminMixin
from countries.models import Country
from countries.tests.factories import CountryFactory, DistrictFactory
from records.models import OperationalRecord
from records.tests.factories import OperationalRecordFactory

pytestmark = pytest.mark.django_db

ADMIN_URLS = [
    "admin:index",
    "admin:records_operationalrecord_changelist",
    "admin:countries_country_changelist",
    "admin:accounts_user_changelist",
]


def staff_country_user(factory, **extra):
    """A country user whose staff/superuser flags were ticked by mistake."""
    return factory(is_staff=True, is_superuser=True, **extra)


class TestAdminGate:
    @pytest.mark.parametrize("url_name", ADMIN_URLS)
    def test_lep_admin_is_admitted(self, client, url_name):
        client.force_login(LEPAdminFactory(is_staff=True, is_superuser=True))

        assert client.get(reverse(url_name)).status_code == 200

    @pytest.mark.parametrize("factory", [CountryAdminFactory, UserFactory])
    @pytest.mark.parametrize("url_name", ADMIN_URLS)
    def test_country_users_are_refused_even_with_staff_and_superuser(
        self, client, factory, url_name
    ):
        client.force_login(staff_country_user(factory))

        response = client.get(reverse(url_name))

        assert response.status_code == 302
        assert reverse("admin:login") in response["Location"]

    def test_country_staff_user_cannot_log_in_through_admin_login(self, client):
        staff_country_user(CountryAdminFactory, username="essos_admin")

        client.post(
            reverse("admin:login"),
            {"username": "essos_admin", "password": "pass-for-tests-only"},
        )

        assert client.get(reverse("admin:index")).status_code == 302

    def test_inactive_lep_admin_is_refused(self, client):
        client.force_login(LEPAdminFactory(is_staff=True, is_superuser=True, is_active=False))

        assert client.get(reverse("admin:index")).status_code == 302

    def test_lep_admin_without_staff_flag_is_refused(self, client):
        client.force_login(LEPAdminFactory(is_staff=False))

        assert client.get(reverse("admin:index")).status_code == 302


class TestAdminQuerysetsAreScoped:
    """Backstop: even if the gate were relaxed, the admin could not leak data."""

    @pytest.fixture
    def setup(self):
        westeros, essos = CountryFactory(code="WES"), CountryFactory(code="ESS")
        OperationalRecordFactory(country=westeros)
        OperationalRecordFactory(country=essos)
        officer = UserFactory(country=westeros)
        request = RequestFactory().get("/admin/")
        request.user = officer
        return westeros, essos, request

    def test_every_tenant_model_admin_is_scoped(self):
        tenant_models = [m for m in admin.site._registry if hasattr(m.objects, "for_user")]

        unscoped = [
            m.__name__
            for m in tenant_models
            if not isinstance(admin.site._registry[m], TenantScopedAdminMixin)
        ]

        assert tenant_models
        assert unscoped == []

    @pytest.mark.parametrize("model", [OperationalRecord, Country, User])
    def test_admin_queryset_only_contains_own_country(self, setup, model):
        westeros, _essos, request = setup

        queryset = admin.site._registry[model].get_queryset(request)

        field = "pk" if model is Country else "country_id"
        assert set(queryset.values_list(field, flat=True)) == {westeros.pk}

    def test_foreign_key_dropdowns_only_offer_own_country(self, setup):
        westeros, essos, request = setup
        DistrictFactory(country=essos)
        record_admin = admin.site._registry[OperationalRecord]

        field = record_admin.formfield_for_foreignkey(
            OperationalRecord._meta.get_field("district"), request
        )

        assert {d.country_id for d in field.queryset} == {westeros.pk}
