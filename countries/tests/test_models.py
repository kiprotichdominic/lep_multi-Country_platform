import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db.models import ProtectedError

from accounts.tests.factories import UserFactory
from countries.tests.factories import CountryFactory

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
