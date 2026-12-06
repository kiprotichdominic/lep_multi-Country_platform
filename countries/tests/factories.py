import string

import factory

from countries.models import Country, CountryConfiguration, District, Program


def _letters(n: int) -> str:
    """Map 0, 1, 2, ... to AAA, AAB, AAC, ... (unique three-letter codes)."""
    letters = string.ascii_uppercase
    return letters[(n // 676) % 26] + letters[(n // 26) % 26] + letters[n % 26]


class CountryFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Country

    code = factory.Sequence(_letters)
    name = factory.Sequence(lambda n: f"Country {n}")
    timezone = "UTC"
    currency = "USD"


class CountryConfigurationFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = CountryConfiguration

    country = factory.SubFactory(CountryFactory)


class DistrictFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = District

    country = factory.SubFactory(CountryFactory)
    code = factory.Sequence(lambda n: f"D{n:03d}")
    name = factory.Sequence(lambda n: f"District {n}")


class ProgramFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Program

    country = factory.SubFactory(CountryFactory)
    code = factory.Sequence(lambda n: f"P{n:03d}")
    name = factory.Sequence(lambda n: f"Program {n}")
