"""Country-specific operational rules.

A country's behaviour (beneficiary reference format, status workflow, extra
record fields) is data, not code. ``countries.presets`` assembles it from
predefined options; this module validates the result and parses it into an
immutable ``CountryRules`` that the rest of the platform reads. The validation
is a second line of defence: it also protects against bugs in presets.

Validation is hand-written rather than using a JSON Schema library: the schema
is small, and cross-field rules (initial status must exist, transitions must
reference known statuses) need code either way.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from django.core.exceptions import ValidationError

SLUG_RE = re.compile(r"^[a-z][a-z0-9_]{0,29}$")

ALLOWED_KEYS = {"reference_pattern", "statuses", "initial_status", "transitions", "extra_fields"}
FIELD_TYPES = {"string", "integer", "boolean", "date"}
FIELD_SPEC_KEYS = {"type", "required", "min", "max", "max_length", "choices", "label"}


@dataclass(frozen=True)
class ExtraFieldSpec:
    name: str
    type: str
    required: bool = False
    label: str = ""
    min: int | None = None
    max: int | None = None
    max_length: int | None = None
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class CountryRules:
    reference_pattern: str
    statuses: tuple[str, ...]
    initial_status: str
    transitions: Mapping[str, tuple[str, ...]]
    extra_fields: Mapping[str, ExtraFieldSpec] = field(default_factory=dict)

    @classmethod
    def from_settings(cls, data: Any) -> CountryRules:
        """Validate a merged settings dict and build rules, or raise ValidationError."""
        errors: list[str] = []
        if not isinstance(data, dict):
            raise ValidationError("Configuration must be a JSON object.")

        unknown = set(data) - ALLOWED_KEYS
        if unknown:
            errors.append(f"Unknown configuration keys: {', '.join(sorted(unknown))}.")

        pattern = _parse_pattern(data.get("reference_pattern"), errors)
        statuses = _parse_statuses(data.get("statuses"), errors)
        initial = data.get("initial_status")
        if statuses and initial not in statuses:
            errors.append(f"initial_status '{initial}' is not one of the configured statuses.")
        transitions = _parse_transitions(data.get("transitions"), set(statuses), errors)
        extra_fields = _parse_extra_fields(data.get("extra_fields"), errors)

        if errors:
            raise ValidationError(errors)

        return cls(
            reference_pattern=pattern,
            statuses=tuple(statuses),
            initial_status=initial,
            transitions=MappingProxyType(transitions),
            extra_fields=MappingProxyType(extra_fields),
        )

    def matches_reference(self, reference: str) -> bool:
        return re.fullmatch(self.reference_pattern, reference) is not None

    def allowed_transitions(self, status: str) -> tuple[str, ...]:
        return self.transitions.get(status, ())

    def can_transition(self, from_status: str, to_status: str) -> bool:
        return to_status in self.allowed_transitions(from_status)


def _parse_pattern(value: Any, errors: list[str]) -> str:
    if not isinstance(value, str) or not value:
        errors.append("reference_pattern must be a non-empty string.")
        return ""
    try:
        re.compile(value)
    except re.error as exc:
        errors.append(f"reference_pattern is not a valid regular expression: {exc}.")
    return value


def _parse_statuses(value: Any, errors: list[str]) -> list[str]:
    if not isinstance(value, list) or not value:
        errors.append("statuses must be a non-empty list.")
        return []
    bad = [s for s in value if not isinstance(s, str) or not SLUG_RE.match(s)]
    if bad:
        errors.append(
            "Each status must be lowercase letters, digits or underscores "
            f"(max 30 characters, starting with a letter): {bad}."
        )
        return []
    if len(set(value)) != len(value):
        errors.append("statuses must not contain duplicates.")
    return value


def _parse_transitions(
    value: Any, statuses: set[str], errors: list[str]
) -> dict[str, tuple[str, ...]]:
    if not isinstance(value, dict):
        errors.append("transitions must be an object mapping a status to its next statuses.")
        return {}
    parsed: dict[str, tuple[str, ...]] = {}
    for source, targets in value.items():
        if statuses and source not in statuses:
            errors.append(f"transitions: unknown source status '{source}'.")
            continue
        if not isinstance(targets, list):
            errors.append(f"transitions['{source}'] must be a list.")
            continue
        unknown = [t for t in targets if t not in statuses]
        if statuses and unknown:
            errors.append(f"transitions['{source}'] references unknown statuses: {unknown}.")
        if source in targets:
            errors.append(f"transitions['{source}'] must not transition to itself.")
        parsed[source] = tuple(targets)
    return parsed


def _parse_extra_fields(value: Any, errors: list[str]) -> dict[str, ExtraFieldSpec]:
    if not isinstance(value, dict):
        errors.append("extra_fields must be an object.")
        return {}
    parsed: dict[str, ExtraFieldSpec] = {}
    for name, spec in value.items():
        prefix = f"extra_fields['{name}']"
        if not SLUG_RE.match(name):
            errors.append(f"{prefix}: name must be a lowercase slug.")
            continue
        if not isinstance(spec, dict):
            errors.append(f"{prefix} must be an object.")
            continue
        unknown = set(spec) - FIELD_SPEC_KEYS
        if unknown:
            errors.append(f"{prefix}: unknown keys {sorted(unknown)}.")
        field_type = spec.get("type")
        if field_type not in FIELD_TYPES:
            errors.append(f"{prefix}: type must be one of {sorted(FIELD_TYPES)}.")
            continue
        if not isinstance(spec.get("required", False), bool):
            errors.append(f"{prefix}: required must be true or false.")
        for bound in ("min", "max"):
            if bound in spec and (field_type != "integer" or not isinstance(spec[bound], int)):
                errors.append(f"{prefix}: {bound} is only allowed as an integer on integer fields.")
        if "max_length" in spec and (
            field_type != "string" or not isinstance(spec["max_length"], int)
        ):
            errors.append(f"{prefix}: max_length is only allowed as an integer on string fields.")
        choices = spec.get("choices", [])
        if choices and (field_type != "string" or not isinstance(choices, list)):
            errors.append(f"{prefix}: choices is only allowed as a list on string fields.")
            choices = []
        parsed[name] = ExtraFieldSpec(
            name=name,
            type=field_type,
            required=bool(spec.get("required", False)),
            label=str(spec.get("label", "")),
            min=spec.get("min"),
            max=spec.get("max"),
            max_length=spec.get("max_length"),
            choices=tuple(choices),
        )
    return parsed
