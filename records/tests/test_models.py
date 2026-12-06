import uuid

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.models import ProtectedError

from countries.tests.factories import CountryFactory, DistrictFactory, ProgramFactory
from records.models import OperationalRecord
from records.tests.factories import OperationalRecordFactory

pytestmark = pytest.mark.django_db

postgres_only = pytest.mark.skipif(
    connection.vendor != "postgresql", reason="composite foreign keys are PostgreSQL-only"
)


class TestBasics:
    def test_valid_record_is_created_with_a_random_public_id(self):
        record = OperationalRecordFactory()

        assert isinstance(record.public_id, uuid.UUID)
        assert record.district.country == record.country
        assert record.rules_version == 1

    def test_public_ids_are_unique_and_not_sequential(self):
        first, second = OperationalRecordFactory.create_batch(2)

        assert first.public_id != second.public_id

    def test_str_is_the_reference(self):
        assert str(OperationalRecordFactory(beneficiary_reference="ESS-000042")) == "ESS-000042"

    def test_default_ordering_is_newest_registration_first(self):
        older = OperationalRecordFactory(registration_date="2026-01-01")
        newer = OperationalRecordFactory(registration_date="2026-06-01")

        assert list(OperationalRecord.objects.all()) == [newer, older]

    def test_reverse_relations(self):
        record = OperationalRecordFactory()

        assert list(record.country.records.all()) == [record]
        assert list(record.created_by.created_records.all()) == [record]


class TestReferenceUniqueness:
    def test_reference_is_unique_within_a_country(self):
        record = OperationalRecordFactory(beneficiary_reference="ESS-000001")

        with pytest.raises(IntegrityError), transaction.atomic():
            OperationalRecordFactory(country=record.country, beneficiary_reference="ESS-000001")

    def test_same_reference_is_allowed_in_another_country(self):
        OperationalRecordFactory(beneficiary_reference="X-000001")

        OperationalRecordFactory(beneficiary_reference="X-000001")  # new country

    def test_uniqueness_is_reported_by_full_clean(self):
        record = OperationalRecordFactory(beneficiary_reference="ESS-000001")
        duplicate = OperationalRecordFactory.build(
            country=record.country,
            district=record.district,
            program=record.program,
            created_by=record.created_by,
            beneficiary_reference="ESS-000001",
        )

        with pytest.raises(ValidationError) as exc:
            duplicate.full_clean()

        assert "already exists in this country" in str(exc.value)


class TestSameCountryRule:
    """A record's district and program must belong to the record's own country."""

    def test_district_from_another_country_is_rejected_on_save(self):
        with pytest.raises(ValidationError) as exc:
            OperationalRecordFactory(district=DistrictFactory())

        assert "district" in exc.value.message_dict

    def test_program_from_another_country_is_rejected_on_save(self):
        with pytest.raises(ValidationError) as exc:
            OperationalRecordFactory(program=ProgramFactory())

        assert "program" in exc.value.message_dict

    def test_clean_reports_cross_country_references(self):
        record = OperationalRecordFactory.build(
            country=CountryFactory(),
            district=DistrictFactory(),
            program=ProgramFactory(),
        )

        with pytest.raises(ValidationError) as exc:
            record.clean()

        assert set(exc.value.message_dict) == {"district", "program"}

    @postgres_only
    @pytest.mark.parametrize("field", ["district", "program"])
    def test_database_rejects_cross_country_reference_even_bypassing_save(self, field):
        record = OperationalRecordFactory()
        foreign = DistrictFactory() if field == "district" else ProgramFactory()

        # queryset.update() skips save() and clean(); only the database can stop it.
        with pytest.raises(IntegrityError), transaction.atomic():
            OperationalRecord.objects.filter(pk=record.pk).update(**{field: foreign})
            connection.check_constraints()  # constraints are DEFERRABLE: force the check


class TestDatabaseChecks:
    @pytest.mark.parametrize("field", ["beneficiary_reference", "status"])
    def test_empty_values_are_rejected_by_database(self, field):
        record = OperationalRecordFactory()

        with pytest.raises(IntegrityError), transaction.atomic():
            OperationalRecord.objects.filter(pk=record.pk).update(**{field: ""})


class TestDeletionProtection:
    @pytest.mark.parametrize("related", ["country", "district", "program", "created_by"])
    def test_referenced_rows_cannot_be_deleted(self, related):
        record = OperationalRecordFactory()

        with pytest.raises(ProtectedError):
            getattr(record, related).delete()
