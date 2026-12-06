import pytest
from django.core.exceptions import ValidationError

from countries.presets import (
    DEFAULT_WORKFLOW,
    FIELD_CATALOGUE,
    WORKFLOWS,
    build_effective_settings,
    reference_example,
    reference_pattern,
)
from countries.rules import CountryRules


@pytest.mark.parametrize("workflow", list(WORKFLOWS))
def test_every_workflow_produces_valid_rules(workflow):
    CountryRules.from_settings(build_effective_settings("ESS", workflow))


def test_every_catalogue_field_produces_valid_rules():
    fields = list(FIELD_CATALOGUE)

    rules = CountryRules.from_settings(
        build_effective_settings("ESS", extra_fields=fields, required_fields=fields)
    )

    assert set(rules.extra_fields) == set(FIELD_CATALOGUE)


def test_defaults_are_standard_workflow_country_code_and_six_digits():
    settings = build_effective_settings("ESS")

    assert DEFAULT_WORKFLOW == "standard"
    assert settings["reference_pattern"] == reference_pattern("ESS", 6)
    assert settings["extra_fields"] == {}


def test_review_workflow_adds_pending_review_step():
    rules = CountryRules.from_settings(build_effective_settings("ULT", "with_review"))

    assert rules.can_transition("registered", "pending_review")
    assert not rules.can_transition("registered", "verified")


def test_reference_format_is_generated_from_prefix_and_digits():
    rules = CountryRules.from_settings(
        build_effective_settings("ULT", reference_prefix="UL", reference_digits=8)
    )

    assert rules.matches_reference("UL-12345678")
    assert not rules.matches_reference("UL-1234567")
    assert reference_example("UL", 8) == "UL-00000001"


def test_selected_fields_get_catalogue_spec_and_required_flag():
    settings = build_effective_settings(
        "ULT", extra_fields=["household_size", "village"], required_fields=["household_size"]
    )

    assert settings["extra_fields"]["household_size"]["required"] is True
    assert settings["extra_fields"]["household_size"]["min"] == 1
    assert settings["extra_fields"]["village"]["required"] is False


@pytest.mark.parametrize(
    ("kwargs", "error_field"),
    [
        ({"workflow": "made_up"}, "workflow"),
        ({"reference_digits": 3}, "reference_digits"),
        ({"reference_digits": 13}, "reference_digits"),
        ({"extra_fields": ["favourite_colour"]}, "extra_fields"),
        ({"required_fields": ["household_size"]}, "required_fields"),
    ],
)
def test_choices_outside_the_predefined_options_are_rejected(kwargs, error_field):
    with pytest.raises(ValidationError) as exc:
        build_effective_settings("ULT", **kwargs)

    assert error_field in exc.value.message_dict


def test_workflow_templates_cannot_be_mutated_by_callers():
    settings = build_effective_settings("ULT", "with_review")
    settings["transitions"]["registered"].append("exited")

    assert "exited" not in WORKFLOWS["with_review"].transitions["registered"]
