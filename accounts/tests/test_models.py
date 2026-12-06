import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from accounts.models import Role
from accounts.tests.factories import CountryAdminFactory, LEPAdminFactory, UserFactory
from countries.tests.factories import CountryFactory

pytestmark = pytest.mark.django_db


def test_auth_user_model_is_custom_user():
    assert get_user_model()._meta.label == "accounts.User"


class TestRoleCountryConstraint:
    """The role/country rule must hold in the database, not only in forms."""

    def test_lep_admin_without_country_is_valid(self):
        user = LEPAdminFactory()

        assert user.country is None

    @pytest.mark.parametrize("role", [Role.COUNTRY_ADMIN, Role.COUNTRY_OFFICER])
    def test_country_role_with_country_is_valid(self, role):
        user = UserFactory(role=role)

        assert user.country is not None

    def test_lep_admin_with_country_is_rejected_by_database(self):
        with pytest.raises(IntegrityError), transaction.atomic():
            LEPAdminFactory(country=CountryFactory())

    @pytest.mark.parametrize("role", [Role.COUNTRY_ADMIN, Role.COUNTRY_OFFICER])
    def test_country_role_without_country_is_rejected_by_database(self, role):
        with pytest.raises(IntegrityError), transaction.atomic():
            UserFactory(role=role, country=None)

    def test_changing_lep_admin_to_country_role_requires_country(self):
        user = LEPAdminFactory()
        user.role = Role.COUNTRY_OFFICER

        with pytest.raises(IntegrityError), transaction.atomic():
            user.save()


class TestCleanValidation:
    """clean() gives field-level errors before the database is reached."""

    def test_lep_admin_with_country_fails_clean(self):
        user = LEPAdminFactory.build(country=CountryFactory())

        with pytest.raises(ValidationError) as exc:
            user.clean()

        assert "country" in exc.value.message_dict

    def test_country_role_without_country_fails_clean(self):
        user = CountryAdminFactory.build(country=None)

        with pytest.raises(ValidationError) as exc:
            user.clean()

        assert "country" in exc.value.message_dict

    def test_role_is_required(self):
        user = UserFactory.build(role="")

        with pytest.raises(ValidationError) as exc:
            user.full_clean(exclude=["password", "country"])

        assert "role" in exc.value.message_dict


class TestManager:
    def test_create_superuser_is_lep_admin_without_country(self):
        user = get_user_model().objects.create_superuser("root", "root@example.org", "x")

        assert user.is_superuser
        assert user.role == Role.LEP_ADMIN
        assert user.country is None

    def test_create_user_requires_explicit_role_and_country(self):
        country = CountryFactory()

        user = get_user_model().objects.create_user(
            "officer", password="x", role=Role.COUNTRY_OFFICER, country=country
        )

        assert user.country == country


class TestRoleHelpers:
    def test_lep_admin_flags(self):
        user = LEPAdminFactory.build()

        assert (user.is_lep_admin, user.is_country_admin, user.is_country_officer) == (
            True,
            False,
            False,
        )

    def test_country_admin_flags(self):
        user = CountryAdminFactory.build()

        assert (user.is_lep_admin, user.is_country_admin, user.is_country_officer) == (
            False,
            True,
            False,
        )

    def test_country_officer_flags(self):
        user = UserFactory.build()

        assert (user.is_lep_admin, user.is_country_admin, user.is_country_officer) == (
            False,
            False,
            True,
        )
