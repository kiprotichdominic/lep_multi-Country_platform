import datetime

import pytest
from django import forms

from countries.presets import FIELD_CATALOGUE, build_effective_settings
from countries.rules import CountryRules
from records import extra_fields


def rules_with(*fields, required=()):
    settings = build_effective_settings("ULT", extra_fields=fields, required_fields=required)
    return CountryRules.from_settings(settings)


def test_every_catalogue_field_gets_a_form_field():
    rules = rules_with(*FIELD_CATALOGUE)

    fields = extra_fields.form_fields_for(rules)

    assert set(fields) == {f"extra__{name}" for name in FIELD_CATALOGUE}


@pytest.mark.parametrize(
    ("name", "field_class"),
    [
        ("household_size", forms.IntegerField),
        ("village", forms.CharField),
        ("date_of_birth", forms.DateField),
        ("head_of_household", forms.TypedChoiceField),
    ],
)
def test_field_types_follow_the_catalogue(name, field_class):
    field = extra_fields.form_fields_for(rules_with(name))[f"extra__{name}"]

    assert isinstance(field, field_class)


def test_limits_labels_and_required_flags_come_from_the_rules():
    fields = extra_fields.form_fields_for(
        rules_with("household_size", "village", required=["household_size"])
    )

    size, village = fields["extra__household_size"], fields["extra__village"]
    assert (size.min_value, size.max_value, size.required) == (1, 50, True)
    assert (village.max_length, village.required) == (100, False)
    assert size.label == "Household size"


def test_yes_no_field_distinguishes_no_from_unanswered():
    field = extra_fields.form_fields_for(rules_with("head_of_household"))[
        "extra__head_of_household"
    ]

    assert field.clean("true") is True
    assert field.clean("false") is False
    assert field.clean("") is None


def test_round_trip_between_stored_json_and_form_values():
    rules = rules_with("household_size", "head_of_household", "date_of_birth", "village")
    stored = {"household_size": 4, "head_of_household": False, "date_of_birth": "1990-04-12"}

    initial = extra_fields.initial_values(stored)
    assert initial["extra__head_of_household"] == "false"

    cleaned = {
        "extra__household_size": 4,
        "extra__head_of_household": False,
        "extra__date_of_birth": datetime.date(1990, 4, 12),
        "extra__village": "",
    }
    assert extra_fields.extra_data_from(cleaned, rules) == stored


def test_service_errors_are_routed_to_their_field():
    rules = rules_with("household_size")

    assert extra_fields.error_field("household_size: must be at least 1.", rules) == (
        "extra__household_size"
    )
    assert extra_fields.error_field("national_id: unknown field", rules) is None
