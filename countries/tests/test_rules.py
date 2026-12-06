import pytest
from django.core.exceptions import ValidationError

from countries.presets import build_effective_settings
from countries.rules import CountryRules


def build(**overrides):
    return CountryRules.from_settings({**build_effective_settings("ESS"), **overrides})


def errors_for(**overrides) -> str:
    with pytest.raises(ValidationError) as exc:
        build(**overrides)
    return " ".join(exc.value.messages)


class TestDefaults:
    """CountryRules also validates raw dicts: a second line of defence against preset bugs."""

    def test_defaults_are_valid(self):
        rules = build()

        assert rules.initial_status == "registered"
        assert "registered" in rules.statuses
        assert rules.extra_fields == {}

    def test_default_reference_pattern_uses_country_code(self):
        rules = build()

        assert rules.matches_reference("ESS-000042")
        assert not rules.matches_reference("WES-000042")
        assert not rules.matches_reference("ESS-42")

    def test_reference_must_match_fully_not_just_a_prefix(self):
        rules = build(reference_pattern=r"ESS-\d{6}")

        assert not rules.matches_reference("ESS-000042-extra")


class TestTransitions:
    def test_allowed_and_disallowed_transitions(self):
        rules = build()

        assert rules.can_transition("registered", "verified")
        assert not rules.can_transition("registered", "enrolled")
        assert rules.allowed_transitions("exited") == ()

    def test_custom_workflow_with_extra_review_step(self):
        rules = build(
            statuses=["registered", "pending_review", "verified"],
            transitions={"registered": ["pending_review"], "pending_review": ["verified"]},
        )

        assert rules.can_transition("registered", "pending_review")
        assert not rules.can_transition("registered", "verified")


class TestValidationErrors:
    def test_unknown_top_level_key_is_rejected(self):
        assert "Unknown configuration keys: statusses" in errors_for(statusses=["a"])

    def test_invalid_regex_is_rejected(self):
        assert "not a valid regular expression" in errors_for(reference_pattern="^(ESS")

    @pytest.mark.parametrize("statuses", [[], "registered", ["Registered"], ["has space"]])
    def test_bad_statuses_are_rejected(self, statuses):
        assert "status" in errors_for(statuses=statuses)

    def test_duplicate_statuses_are_rejected(self):
        message = errors_for(
            statuses=["registered", "registered"], transitions={}, initial_status="registered"
        )

        assert "duplicates" in message

    def test_initial_status_must_be_a_known_status(self):
        assert "initial_status 'new'" in errors_for(initial_status="new")

    def test_transition_to_unknown_status_is_rejected(self):
        message = errors_for(transitions={"registered": ["approved"]})

        assert "unknown statuses: ['approved']" in message

    def test_transition_from_unknown_status_is_rejected(self):
        assert "unknown source status 'draft'" in errors_for(transitions={"draft": ["registered"]})

    def test_self_transition_is_rejected(self):
        assert "must not transition to itself" in errors_for(
            transitions={"registered": ["registered"]}
        )

    def test_all_errors_are_reported_together(self):
        with pytest.raises(ValidationError) as exc:
            build(reference_pattern="", initial_status="nope", unknown_key=1)

        assert len(exc.value.messages) == 3

    def test_non_object_configuration_is_rejected(self):
        with pytest.raises(ValidationError):
            CountryRules.from_settings(["not", "an", "object"])


class TestExtraFields:
    def test_valid_extra_fields_are_parsed(self):
        rules = build(
            extra_fields={
                "household_size": {"type": "integer", "required": True, "min": 1},
                "village": {"type": "string", "max_length": 50},
                "tier": {"type": "string", "choices": ["a", "b"]},
            }
        )

        spec = rules.extra_fields["household_size"]
        assert (spec.type, spec.required, spec.min) == ("integer", True, 1)
        assert rules.extra_fields["tier"].choices == ("a", "b")
        assert rules.extra_fields["village"].required is False

    @pytest.mark.parametrize(
        ("spec", "expected"),
        [
            ({"type": "float"}, "type must be one of"),
            ({"type": "integer", "colour": "red"}, "unknown keys"),
            ({"type": "string", "min": 1}, "min is only allowed"),
            ({"type": "integer", "max_length": 5}, "max_length is only allowed"),
            ({"type": "integer", "choices": ["a"]}, "choices is only allowed"),
            ({"type": "string", "required": "yes"}, "required must be true or false"),
            ("integer", "must be an object"),
        ],
    )
    def test_invalid_field_specs_are_rejected(self, spec, expected):
        assert expected in errors_for(extra_fields={"field": spec})

    def test_field_name_must_be_a_slug(self):
        assert "lowercase slug" in errors_for(extra_fields={"Household Size": {"type": "integer"}})

    def test_rules_are_immutable(self):
        rules = build()

        with pytest.raises(TypeError):
            rules.transitions["registered"] = ("exited",)
