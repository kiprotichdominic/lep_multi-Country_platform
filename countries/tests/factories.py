import string

import factory

from countries.models import Country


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
