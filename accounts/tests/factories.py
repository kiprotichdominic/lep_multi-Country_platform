import factory

from accounts.models import Role, User
from countries.tests.factories import CountryFactory


class UserFactory(factory.django.DjangoModelFactory):
    """Defaults to a Country Officer with its own country."""

    class Meta:
        model = User
        skip_postgeneration_save = True

    username = factory.Sequence(lambda n: f"user{n}")
    email = factory.LazyAttribute(lambda u: f"{u.username}@example.org")
    role = Role.COUNTRY_OFFICER
    country = factory.SubFactory(CountryFactory)
    password = factory.django.Password("pass-for-tests-only")


class LEPAdminFactory(UserFactory):
    role = Role.LEP_ADMIN
    country = None


class CountryAdminFactory(UserFactory):
    role = Role.COUNTRY_ADMIN
