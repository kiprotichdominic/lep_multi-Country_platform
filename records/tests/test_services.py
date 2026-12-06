import datetime

import pytest
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied, ValidationError

from accounts.tests.factories import CountryAdminFactory, LEPAdminFactory, UserFactory
from countries.tests.factories import (
    CountryConfigurationFactory,
    CountryFactory,
    DistrictFactory,
    ProgramFactory,
)
from records import services
from records.models import OperationalRecord
from records.services import (
    InvalidTransition,
    allowed_transitions_for,
    change_status,
    create_record,
    update_record,
)
from records.tests.factories import OperationalRecordFactory

pytestmark = pytest.mark.django_db

TODAY = datetime.date(2026, 12, 6)


@pytest.fixture
def essos():
    country = CountryFactory(code="ESS", name="Essos", timezone="UTC")
    DistrictFactory(country=country, code="MEE", name="Meereen")
    ProgramFactory(country=country, code="CASH", name="Cash Transfers")
    return country


@pytest.fixture
def officer(essos):
    return UserFactory(country=essos)


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch):
    """Freeze 'now' at 2026-12-06 12:00 UTC unless a test overrides it."""

    def set_now(value: datetime.datetime):
        monkeypatch.setattr(services.timezone, "now", lambda: value)

    set_now(datetime.datetime(2026, 12, 6, 12, 0, tzinfo=datetime.UTC))
    return set_now


def payload(**overrides):
    data = {
        "beneficiary_reference": "ESS-000001",
        "district_code": "MEE",
        "program_code": "CASH",
        "registration_date": TODAY,
    }
    data.update(overrides)
    return data


def field_errors(exc_info) -> dict[str, list[str]]:
    return exc_info.value.message_dict


class TestCreate:
    def test_officer_creates_record_in_own_country(self, essos, officer):
        record = create_record(user=officer, **payload(beneficiary_reference="  ESS-000001 "))

        assert record.pk is not None
        assert record.country == essos
        assert record.beneficiary_reference == "ESS-000001"  # trimmed
        assert record.status == "registered"
        assert record.created_by == officer
        assert record.rules_version == 1

    def test_country_in_request_is_ignored_for_country_users(self, essos, officer):
        westeros = CountryFactory(code="WES")

        record = create_record(user=officer, country=westeros, **payload())

        assert record.country == essos

    def test_lep_admin_must_choose_a_country(self, essos):
        with pytest.raises(ValidationError) as exc:
            create_record(user=LEPAdminFactory(), **payload())

        assert "country" in field_errors(exc)

    def test_lep_admin_creates_in_chosen_country(self, essos):
        record = create_record(user=LEPAdminFactory(), country=essos, **payload())

        assert record.country == essos

    @pytest.mark.parametrize("user", [AnonymousUser(), None])
    def test_unclassified_users_cannot_create(self, essos, user):
        with pytest.raises(PermissionDenied):
            create_record(user=user, **payload())

    def test_inactive_user_cannot_create(self, essos):
        with pytest.raises(PermissionDenied):
            create_record(user=UserFactory(country=essos, is_active=False), **payload())

    def test_rules_version_records_configuration_version(self, essos, officer):
        config = CountryConfigurationFactory(country=essos)
        config.workflow = "with_review"
        config.save()  # version 2

        record = create_record(user=officer, **payload())

        assert record.rules_version == 2

    def test_inactive_country_rejects_new_records(self, essos, officer):
        essos.is_active = False
        essos.save()

        with pytest.raises(ValidationError) as exc:
            create_record(user=officer, **payload())

        assert "not active" in field_errors(exc)["country"][0]


class TestFieldValidation:
    def test_reference_must_match_country_format_with_example(self, essos, officer):
        with pytest.raises(ValidationError) as exc:
            create_record(user=officer, **payload(beneficiary_reference="WES-000001"))

        assert "e.g. ESS-000001" in field_errors(exc)["beneficiary_reference"][0]

    def test_configured_reference_format_is_used(self, essos, officer):
        CountryConfigurationFactory(country=essos, reference_prefix="ES", reference_digits=8)

        record = create_record(user=officer, **payload(beneficiary_reference="ES-00000001"))

        assert record.beneficiary_reference == "ES-00000001"

    def test_duplicate_reference_in_same_country(self, essos, officer):
        create_record(user=officer, **payload())

        with pytest.raises(ValidationError) as exc:
            create_record(user=officer, **payload())

        assert "already exists in Essos" in field_errors(exc)["beneficiary_reference"][0]

    def test_district_must_exist_in_the_country(self, essos, officer):
        DistrictFactory(code="WIN")  # exists, but in another country

        with pytest.raises(ValidationError) as exc:
            create_record(user=officer, **payload(district_code="WIN"))

        assert "Unknown district 'WIN' for Essos" in field_errors(exc)["district"][0]

    def test_program_must_exist_in_the_country(self, essos, officer):
        with pytest.raises(ValidationError) as exc:
            create_record(user=officer, **payload(program_code="NOPE"))

        assert "Unknown program" in field_errors(exc)["program"][0]

    def test_inactive_program_accepts_no_new_records(self, essos, officer):
        ProgramFactory(country=essos, code="OLD", name="Old program", is_active=False)

        with pytest.raises(ValidationError) as exc:
            create_record(user=officer, **payload(program_code="OLD"))

        assert "not accepting new records" in field_errors(exc)["program"][0]

    def test_all_problems_are_reported_together(self, essos, officer):
        with pytest.raises(ValidationError) as exc:
            create_record(
                user=officer,
                **payload(beneficiary_reference="bad", district_code="X", program_code="Y"),
            )

        assert set(field_errors(exc)) == {"beneficiary_reference", "district", "program"}


class TestRegistrationDateUsesCountryLocalDate:
    """'Today' is the country's local date, not the server's or UTC's."""

    def test_future_date_is_rejected(self, essos, officer):
        with pytest.raises(ValidationError) as exc:
            create_record(user=officer, **payload(registration_date=TODAY.replace(day=7)))

        assert "future" in field_errors(exc)["registration_date"][0]

    def test_same_day_registration_ahead_of_utc_is_accepted(self, essos, officer, fixed_clock):
        # 22:30 UTC on the 6th is already 01:30 on the 7th in Nairobi (UTC+3).
        essos.timezone = "Africa/Nairobi"
        essos.save()
        fixed_clock(datetime.datetime(2026, 12, 6, 22, 30, tzinfo=datetime.UTC))

        record = create_record(user=officer, **payload(registration_date=TODAY.replace(day=7)))

        assert record.registration_date == datetime.date(2026, 12, 7)

    def test_same_instant_in_a_utc_country_is_still_the_6th(self, essos, officer, fixed_clock):
        fixed_clock(datetime.datetime(2026, 12, 6, 22, 30, tzinfo=datetime.UTC))

        with pytest.raises(ValidationError):
            create_record(user=officer, **payload(registration_date=TODAY.replace(day=7)))


class TestExtraFields:
    @pytest.fixture(autouse=True)
    def configured(self, essos):
        CountryConfigurationFactory(
            country=essos,
            extra_fields=["household_size", "village", "head_of_household", "date_of_birth"],
            required_fields=["household_size"],
        )

    def test_valid_values_are_stored_and_empty_optionals_dropped(self, officer):
        extra = {
            "household_size": 5,
            "village": "Riverside",
            "head_of_household": True,
            "date_of_birth": "1990-04-12",
        }

        record = create_record(user=officer, **payload(extra_data={**extra, "village": ""}))

        assert record.extra_data == {k: v for k, v in extra.items() if k != "village"}

    @pytest.mark.parametrize(
        ("extra", "message"),
        [
            ({}, "household_size: this field is required."),
            ({"household_size": None}, "household_size: this field is required."),
            ({"household_size": "5"}, "household_size: must be a whole number."),
            ({"household_size": True}, "household_size: must be a whole number."),
            ({"household_size": 0}, "household_size: must be at least 1."),
            ({"household_size": 51}, "household_size: must be at most 50."),
            ({"household_size": 2, "village": "x" * 101}, "village: must be at most 100"),
            ({"household_size": 2, "head_of_household": "yes"}, "must be true or false."),
            ({"household_size": 2, "date_of_birth": "12/04/1990"}, "YYYY-MM-DD"),
            ({"household_size": 2, "national_id": "123"}, "national_id: unknown field"),
        ],
    )
    def test_invalid_values_are_rejected(self, officer, extra, message):
        with pytest.raises(ValidationError) as exc:
            create_record(user=officer, **payload(extra_data=extra))

        assert any(message in m for m in field_errors(exc)["extra_data"])

    def test_extra_data_must_be_an_object(self, officer):
        with pytest.raises(ValidationError) as exc:
            create_record(user=officer, **payload(extra_data=["household_size"]))

        assert "Must be an object" in field_errors(exc)["extra_data"][0]

    def test_country_without_extra_fields_rejects_any(self, officer):
        other = CountryFactory(timezone="UTC")
        DistrictFactory(country=other, code="D1")
        ProgramFactory(country=other, code="P1")
        user = UserFactory(country=other)

        with pytest.raises(ValidationError) as exc:
            create_record(
                user=user,
                beneficiary_reference=f"{other.code}-000001",
                district_code="D1",
                program_code="P1",
                registration_date=TODAY,
                extra_data={"household_size": 3},
            )

        assert "unknown field" in field_errors(exc)["extra_data"][0]


class TestUpdate:
    def test_details_can_be_updated_and_own_reference_is_not_a_duplicate(self, essos, officer):
        record = create_record(user=officer, **payload())
        DistrictFactory(country=essos, code="BRA", name="Braavos")

        update_record(user=officer, record=record, **payload(district_code="BRA"))

        record.refresh_from_db()
        assert record.district.code == "BRA"
        assert record.status == "registered"

    def test_record_keeps_its_inactive_program(self, essos, officer):
        record = create_record(user=officer, **payload())
        record.program.is_active = False
        record.program.save()

        update_record(user=officer, record=record, **payload())  # no error

    def test_user_from_another_country_cannot_update(self, essos, officer):
        record = create_record(user=officer, **payload())
        stranger = UserFactory(country=CountryFactory())

        with pytest.raises(PermissionDenied):
            update_record(user=stranger, record=record, **payload())

    def test_lost_uniqueness_race_becomes_a_validation_error(self, essos, officer):
        first = create_record(user=officer, **payload())
        second = create_record(user=officer, **payload(beneficiary_reference="ESS-000002"))
        second.beneficiary_reference = first.beneficiary_reference

        with pytest.raises(ValidationError) as exc:
            services._save_unique(second, essos)

        assert "already exists" in field_errors(exc)["beneficiary_reference"][0]


class TestChangeStatus:
    def test_allowed_transition_is_saved(self, essos, officer):
        record = create_record(user=officer, **payload())

        change_status(user=officer, record=record, new_status="verified")

        record.refresh_from_db()
        assert record.status == "verified"

    def test_disallowed_transition_raises_with_details(self, essos, officer):
        record = create_record(user=officer, **payload())

        with pytest.raises(InvalidTransition) as exc:
            change_status(user=officer, record=record, new_status="enrolled")

        assert exc.value.code == "invalid_transition"
        assert (exc.value.from_status, exc.value.to_status) == ("registered", "enrolled")
        assert exc.value.allowed == ("verified", "rejected")
        assert "not allowed in Essos" in exc.value.messages[0]
        record.refresh_from_db()
        assert record.status == "registered"

    def test_same_status_is_a_no_op(self, essos, officer):
        record = create_record(user=officer, **payload())

        change_status(user=officer, record=record, new_status="registered")

    def test_review_workflow_cannot_be_skipped(self, essos, officer):
        CountryConfigurationFactory(country=essos, workflow="with_review")
        record = create_record(user=officer, **payload())

        with pytest.raises(InvalidTransition):
            change_status(user=officer, record=record, new_status="verified")
        change_status(user=officer, record=record, new_status="pending_review")

    def test_user_from_another_country_cannot_change_status(self, essos, officer):
        record = create_record(user=officer, **payload())
        stranger = CountryAdminFactory(country=CountryFactory())

        with pytest.raises(PermissionDenied):
            change_status(user=stranger, record=record, new_status="verified")

    def test_allowed_transitions_for_is_empty_for_other_countries(self, essos, officer):
        record = OperationalRecordFactory(country=essos)
        stranger = UserFactory(country=CountryFactory())

        assert allowed_transitions_for(officer, record) == ("verified", "rejected")
        assert allowed_transitions_for(stranger, record) == ()

    def test_check_uses_the_locked_database_row_not_a_stale_copy(self, essos, officer):
        record = create_record(user=officer, **payload())
        stale = OperationalRecord.objects.get(pk=record.pk)  # status "registered" in memory
        change_status(user=officer, record=record, new_status="verified")

        # registered -> enrolled would be refused; verified -> enrolled is allowed.
        change_status(user=officer, record=stale, new_status="enrolled")

        assert stale.status == "enrolled"


class TestGeneratedReferences:
    def test_first_reference_in_a_country(self, essos):
        assert services.next_reference(essos) == "ESS-000001"

    def test_blank_reference_is_generated_on_create(self, essos, officer):
        first = create_record(user=officer, **payload(beneficiary_reference=""))
        second = create_record(user=officer, **payload(beneficiary_reference="   "))

        assert (first.beneficiary_reference, second.beneficiary_reference) == (
            "ESS-000001",
            "ESS-000002",
        )

    def test_reference_may_be_omitted_entirely(self, essos, officer):
        data = payload()
        del data["beneficiary_reference"]

        assert create_record(user=officer, **data).beneficiary_reference == "ESS-000001"

    def test_numbering_continues_after_hand_typed_references(self, essos, officer):
        create_record(user=officer, **payload(beneficiary_reference="ESS-000041"))

        assert services.next_reference(essos) == "ESS-000042"

    def test_numbering_is_per_country_and_ignores_other_formats(self, essos, officer):
        OperationalRecordFactory(beneficiary_reference="ESS-000900")  # another country
        create_record(user=officer, **payload(beneficiary_reference="ESS-000005"))
        CountryConfigurationFactory(country=essos, reference_prefix="ES", reference_digits=8)

        # The old ESS-000005 is not in the current format, so numbering restarts.
        assert services.next_reference(essos) == "ES-00000001"

    def test_duplicate_on_save_is_retried(self, essos, officer, monkeypatch):
        # Real concurrent races are covered in test_concurrency.py (PostgreSQL).
        # Here: the save reports a taken reference once, then succeeds.
        real_save = services._save_unique
        calls = []

        def save_rejected_once(record, country):
            calls.append(record.beneficiary_reference)
            if len(calls) == 1:
                raise ValidationError({"beneficiary_reference": ["... already exists ..."]})
            return real_save(record, country)

        monkeypatch.setattr(services, "_save_unique", save_rejected_once)

        record = create_record(user=officer, **payload(beneficiary_reference=""))

        assert len(calls) == 2
        assert record.pk is not None

    def test_other_errors_are_not_retried(self, essos, officer, monkeypatch):
        calls = []
        real_validate = services.validate_record_data

        def counting_validate(*args, **kwargs):
            calls.append(1)
            return real_validate(*args, **kwargs)

        monkeypatch.setattr(services, "validate_record_data", counting_validate)

        with pytest.raises(ValidationError):
            create_record(user=officer, **payload(beneficiary_reference="", district_code="X"))

        assert len(calls) == 1

    def test_hand_typed_duplicate_is_not_silently_renumbered(self, essos, officer):
        create_record(user=officer, **payload(beneficiary_reference="ESS-000001"))

        with pytest.raises(ValidationError):
            create_record(user=officer, **payload(beneficiary_reference="ESS-000001"))

    def test_exhausted_numbers_are_reported(self, essos, officer):
        CountryConfigurationFactory(country=essos, reference_digits=4)
        create_record(user=officer, **payload(beneficiary_reference="ESS-9999"))

        with pytest.raises(ValidationError) as exc:
            services.next_reference(essos)

        assert "Increase the number of digits" in field_errors(exc)["beneficiary_reference"][0]
