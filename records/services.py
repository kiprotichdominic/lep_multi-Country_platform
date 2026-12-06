"""
Record service: the single entry point for creating and changing records.
The API, the web UI and the Django admin all go through these functions, so
country rules are enforced identically everywhere:

* the record's country comes from the user, never from the request (LEP
  Administrators must name it explicitly);
* reference format, district, program, registration date and extra fields
  are checked against the country's configuration;
* new records always start in the workflow's initial status;
* status changes follow the country's workflow, under a row lock.

Errors are Django ``ValidationError`` (field errors -> 400), ``InvalidTransition``
(a ValidationError carrying from/to/allowed), and ``PermissionDenied``.
"""

from __future__ import annotations

import datetime
import re
from dataclasses import dataclass
from typing import Any
from zoneinfo import ZoneInfo

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from countries.models import Country, District, Program
from countries.rules import CountryRules, ExtraFieldSpec
from countries.tenancy import can_access_country, sees_all_countries, visible_country_id

from .models import OperationalRecord
from .workflows import get_workflow


class InvalidTransition(ValidationError):
    def __init__(self, from_status: str, to_status: str, allowed: tuple[str, ...], country: str):
        self.from_status = from_status
        self.to_status = to_status
        self.allowed = allowed
        super().__init__(
            f"Transition {from_status} → {to_status} is not allowed in {country}.",
            code="invalid_transition",
        )


@dataclass(frozen=True)
class RecordData:
    """Validated, resolved values ready to be written to a record."""

    beneficiary_reference: str
    district: District
    program: Program
    registration_date: datetime.date
    extra_data: dict[str, Any]


# --- Country resolution -----------------------------------------------------------


def resolve_country_for_create(user: Any, requested: Country | None) -> Country:
    """Country a new record belongs to. Country users: always their own."""
    if not getattr(user, "is_active", False):
        raise PermissionDenied("Inactive users cannot create records.")
    own_country_id = visible_country_id(user)
    if own_country_id is not None:
        # Whatever the request said, country users only ever write to their country.
        return Country.objects.get(pk=own_country_id)
    if sees_all_countries(user):
        if requested is None:
            raise ValidationError({"country": ["LEP Administrators must choose a country."]})
        return requested
    raise PermissionDenied("You are not allowed to create records.")


def local_today(country: Country) -> datetime.date:
    """Today's date in the country's own timezone (not the server's, not UTC)."""
    return timezone.now().astimezone(ZoneInfo(country.timezone)).date()


# --- Validation --------------------------------------------------------------------


def validate_record_data(
    country: Country,
    *,
    beneficiary_reference: str,
    district_code: str,
    program_code: str,
    registration_date: datetime.date,
    extra_data: Any = None,
    instance: OperationalRecord | None = None,
) -> RecordData:
    """Check values against the country's rules. Reports every problem at once."""
    if not country.is_active:
        raise ValidationError({"country": [f"{country.name} is not active."]})

    rules = country.get_rules()
    errors: dict[str, list[str]] = {}
    reference = (beneficiary_reference or "").strip()

    if not rules.matches_reference(reference):
        errors.setdefault("beneficiary_reference", []).append(
            f"Must match {country.name}'s reference format, e.g. {country.reference_example()}."
        )
    else:
        duplicates = OperationalRecord.objects.filter(
            country=country, beneficiary_reference=reference
        )
        if instance is not None and instance.pk:
            duplicates = duplicates.exclude(pk=instance.pk)
        if duplicates.exists():
            errors.setdefault("beneficiary_reference", []).append(
                f"A record with this reference already exists in {country.name}."
            )

    district = District.objects.filter(country=country, code=district_code).first()
    if district is None:
        errors.setdefault("district", []).append(
            f"Unknown district '{district_code}' for {country.name}."
        )

    program = Program.objects.filter(country=country, code=program_code).first()
    if program is None:
        errors.setdefault("program", []).append(
            f"Unknown program '{program_code}' for {country.name}."
        )
    elif not program.is_active and (instance is None or instance.program_id != program.pk):
        errors.setdefault("program", []).append(f"{program.name} is not accepting new records.")

    if registration_date > local_today(country):
        errors.setdefault("registration_date", []).append(
            "Registration date cannot be in the future."
        )

    cleaned_extra = _validate_extra_data(rules, extra_data, errors)
    get_workflow(country).validate_create(
        {"beneficiary_reference": reference, "extra_data": cleaned_extra}, errors
    )

    if errors:
        raise ValidationError(errors)
    return RecordData(reference, district, program, registration_date, cleaned_extra)


def _validate_extra_data(
    rules: CountryRules, value: Any, errors: dict[str, list[str]]
) -> dict[str, Any]:
    value = {} if value is None else value
    if not isinstance(value, dict):
        errors.setdefault("extra_data", []).append("Must be an object of field values.")
        return {}

    field_errors: list[str] = []
    for name in value.keys() - rules.extra_fields.keys():
        field_errors.append(f"{name}: unknown field for this country.")
    for name, spec in rules.extra_fields.items():
        if name not in value or value[name] in (None, ""):
            if spec.required:
                field_errors.append(f"{name}: this field is required.")
            continue
        problem = _check_extra_value(spec, value[name])
        if problem:
            field_errors.append(f"{name}: {problem}")

    if field_errors:
        errors.setdefault("extra_data", []).extend(sorted(field_errors))
    return {k: v for k, v in value.items() if k in rules.extra_fields and v not in (None, "")}


def _check_extra_value(spec: ExtraFieldSpec, value: Any) -> str | None:
    if spec.type == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            return "must be a whole number."
        if spec.min is not None and value < spec.min:
            return f"must be at least {spec.min}."
        if spec.max is not None and value > spec.max:
            return f"must be at most {spec.max}."
    elif spec.type == "boolean":
        if not isinstance(value, bool):
            return "must be true or false."
    elif spec.type == "string":
        if not isinstance(value, str):
            return "must be text."
        if spec.max_length is not None and len(value) > spec.max_length:
            return f"must be at most {spec.max_length} characters."
        if spec.choices and value not in spec.choices:
            return f"must be one of {', '.join(spec.choices)}."
    elif spec.type == "date":
        try:
            datetime.date.fromisoformat(value)
        except (TypeError, ValueError):
            return "must be a date in YYYY-MM-DD format."
    return None


# --- Reference numbers ------------------------------------------------------------

#: Attempts to find a free generated reference when concurrent creates collide.
REFERENCE_ATTEMPTS = 5


def next_reference(country: Country) -> str:
    """The next free reference in the country's format, e.g. ESS-000043.

    Takes the highest existing reference *in the current format* and adds one.
    References typed in by hand in the same format count too, so generated ones
    never collide with them. Numbers are zero-padded to a fixed width, so the
    highest string is also the highest number.
    """
    prefix, digits = country.reference_format()
    highest = (
        OperationalRecord.objects.filter(
            country=country,
            beneficiary_reference__regex=rf"^{re.escape(prefix)}-[0-9]{{{digits}}}$",
        )
        .order_by("-beneficiary_reference")
        .values_list("beneficiary_reference", flat=True)
        .first()
    )
    number = int(highest.rsplit("-", 1)[1]) + 1 if highest else 1
    if number >= 10**digits:
        raise ValidationError(
            {
                "beneficiary_reference": [
                    f"All {digits}-digit references for {country.name} are used. "
                    "Increase the number of digits in the country configuration."
                ]
            }
        )
    return f"{prefix}-{number:0{digits}d}"


# --- Commands -----------------------------------------------------------------------


def create_record(
    *,
    user: Any,
    beneficiary_reference: str = "",
    district_code: str,
    program_code: str,
    registration_date: datetime.date,
    extra_data: Any = None,
    country: Country | None = None,
    instance: OperationalRecord | None = None,
) -> OperationalRecord:
    """Create a record. ``country`` is only honoured for LEP Administrators.

    A blank ``beneficiary_reference`` is generated: the next free number in the
    country's format. Generation locks the country's row until the record is
    saved, so simultaneous creates in one country take numbers one after another
    instead of colliding (other countries are not affected). The retry only
    covers the rare case of a hand-typed reference landing on the same number.
    """
    country = resolve_country_for_create(user, country)
    generate = not (beneficiary_reference or "").strip()
    record = instance or OperationalRecord()

    for attempt in range(REFERENCE_ATTEMPTS):
        try:
            with transaction.atomic():
                if generate:
                    # Serialises reference generation per country (no-op on SQLite,
                    # which only allows one writer at a time anyway).
                    Country.objects.select_for_update().filter(pk=country.pk).exists()
                reference = next_reference(country) if generate else beneficiary_reference
                data = validate_record_data(
                    country,
                    beneficiary_reference=reference,
                    district_code=district_code,
                    program_code=program_code,
                    registration_date=registration_date,
                    extra_data=extra_data,
                )
                record.country = country
                _apply(record, data)
                record.status = get_workflow(country).initial_status()
                record.rules_version = _rules_version(country)
                record.created_by = user
                _save_unique(record, country)
            return record
        except ValidationError as exc:
            retry = generate and attempt < REFERENCE_ATTEMPTS - 1 and _is_duplicate_reference(exc)
            if not retry:
                raise
    raise AssertionError("unreachable")  # pragma: no cover


def _is_duplicate_reference(exc: ValidationError) -> bool:
    """Only a taken reference is worth retrying; any other error is final."""
    errors = getattr(exc, "message_dict", {})
    return set(errors) == {"beneficiary_reference"} and any(
        "already exists" in message for message in errors["beneficiary_reference"]
    )


def update_record(
    *,
    user: Any,
    record: OperationalRecord,
    beneficiary_reference: str,
    district_code: str,
    program_code: str,
    registration_date: datetime.date,
    extra_data: Any = None,
) -> OperationalRecord:
    """Edit a record's details. Country and status cannot change here."""
    _require_access(user, record)
    data = validate_record_data(
        record.country,
        beneficiary_reference=beneficiary_reference,
        district_code=district_code,
        program_code=program_code,
        registration_date=registration_date,
        extra_data=extra_data,
        instance=record,
    )
    _apply(record, data)
    _save_unique(record, record.country)
    return record


def change_status(*, user: Any, record: OperationalRecord, new_status: str) -> OperationalRecord:
    """Move a record to ``new_status`` if the country's workflow allows it."""
    _require_access(user, record)
    with transaction.atomic():
        # Lock the row so two concurrent changes cannot both pass the check.
        locked = OperationalRecord.objects.select_for_update().get(pk=record.pk)
        current = locked.status
        if new_status == current:
            return locked
        workflow = get_workflow(locked.country)
        allowed = workflow.allowed_transitions(user, locked)
        if new_status not in allowed:
            raise InvalidTransition(current, new_status, allowed, locked.country.name)
        locked.status = new_status
        locked.save(update_fields=["status", "updated_at"])
        workflow.on_transition(locked, current, new_status, user)
    record.status = locked.status
    record.updated_at = locked.updated_at
    return record


def allowed_transitions_for(user: Any, record: OperationalRecord) -> tuple[str, ...]:
    """What a UI should offer: the statuses ``user`` may move ``record`` to."""
    if not can_access_country(user, record.country_id):
        return ()
    return get_workflow(record.country).allowed_transitions(user, record)


# --- Helpers ------------------------------------------------------------------------


def _require_access(user: Any, record: OperationalRecord) -> None:
    if not getattr(user, "is_active", False) or not can_access_country(user, record.country_id):
        raise PermissionDenied("You cannot change records of this country.")


def _apply(record: OperationalRecord, data: RecordData) -> None:
    record.beneficiary_reference = data.beneficiary_reference
    record.district = data.district
    record.program = data.program
    record.registration_date = data.registration_date
    record.extra_data = data.extra_data


def _rules_version(country: Country) -> int:
    try:
        return country.configuration.version
    except ObjectDoesNotExist:
        return 1


def _save_unique(record: OperationalRecord, country: Country) -> None:
    """Save, turning a lost uniqueness race into the same error as the pre-check."""
    try:
        with transaction.atomic():
            record.save()
    except IntegrityError as exc:
        if "unique" not in str(exc).lower():
            raise
        raise ValidationError(
            {
                "beneficiary_reference": [
                    f"A record with this reference already exists in {country.name}."
                ]
            }
        ) from exc
