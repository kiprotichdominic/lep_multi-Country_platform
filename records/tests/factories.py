import datetime

import factory

from accounts.tests.factories import UserFactory
from countries.tests.factories import CountryFactory, DistrictFactory, ProgramFactory
from records.models import OperationalRecord


class OperationalRecordFactory(factory.django.DjangoModelFactory):
    """A valid record whose district, program and creator share its country."""

    class Meta:
        model = OperationalRecord

    country = factory.SubFactory(CountryFactory)
    beneficiary_reference = factory.Sequence(lambda n: f"REF-{n:06d}")
    district = factory.SubFactory(DistrictFactory, country=factory.SelfAttribute("..country"))
    program = factory.SubFactory(ProgramFactory, country=factory.SelfAttribute("..country"))
    status = "registered"
    registration_date = factory.LazyFunction(datetime.date.today)
    created_by = factory.SubFactory(UserFactory, country=factory.SelfAttribute("..country"))
