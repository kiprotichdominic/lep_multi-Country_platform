"""Predefined building blocks for country configuration.

Admins never write rules by hand. They pick from options defined here, in code,
where every option is reviewed and tested:

* a **workflow preset** (statuses and allowed transitions),
* a **reference format** (prefix + number of digits; the regex is generated),
* **extra record fields** chosen from a fixed catalogue, each optionally required.

``build_effective_settings`` turns those choices into the settings dict that
``CountryRules`` validates and exposes. A country whose needs fall outside these
options gets a new preset or catalogue entry through a normal code change, or a
registered workflow class for genuinely different behaviour.
"""

import copy
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from django.core.exceptions import ValidationError

# --- Workflow presets ------------------------------------------------------------


@dataclass(frozen=True)
class WorkflowPreset:
    key: str
    label: str
    description: str
    statuses: tuple[str, ...]
    initial_status: str
    transitions: dict[str, list[str]] = field(default_factory=dict)


WORKFLOWS: dict[str, WorkflowPreset] = {
    preset.key: preset
    for preset in [
        WorkflowPreset(
            key="standard",
            label="Standard",
            description="registered → verified → enrolled → exited; can be rejected "
            "at registration or verification.",
            statuses=("registered", "verified", "enrolled", "exited", "rejected"),
            initial_status="registered",
            transitions={
                "registered": ["verified", "rejected"],
                "verified": ["enrolled", "rejected"],
                "enrolled": ["exited"],
            },
        ),
        WorkflowPreset(
            key="with_review",
            label="With review step",
            description="Adds pending_review between registration and verification, "
            "so every registration is checked before it is verified.",
            statuses=("registered", "pending_review", "verified", "enrolled", "exited", "rejected"),
            initial_status="registered",
            transitions={
                "registered": ["pending_review", "rejected"],
                "pending_review": ["verified", "rejected"],
                "verified": ["enrolled", "rejected"],
                "enrolled": ["exited"],
            },
        ),
    ]
}
DEFAULT_WORKFLOW = "standard"
WORKFLOW_CHOICES = [(w.key, w.label) for w in WORKFLOWS.values()]

# --- Reference format -------------------------------------------------------------

DEFAULT_REFERENCE_DIGITS = 6
MIN_REFERENCE_DIGITS = 4
MAX_REFERENCE_DIGITS = 12


def reference_pattern(prefix: str, digits: int) -> str:
    return rf"^{re.escape(prefix)}-\d{{{digits}}}$"


def reference_example(prefix: str, digits: int) -> str:
    return f"{prefix}-{'1'.zfill(digits)}"


# --- Extra field catalogue -------------------------------------------------------

FIELD_CATALOGUE: dict[str, dict[str, Any]] = {
    "household_size": {"type": "integer", "min": 1, "max": 50, "label": "Household size"},
    "head_of_household": {"type": "boolean", "label": "Beneficiary is head of household"},
    "national_id": {"type": "string", "max_length": 30, "label": "National ID number"},
    "phone_number": {"type": "string", "max_length": 20, "label": "Phone number"},
    "date_of_birth": {"type": "date", "label": "Date of birth"},
    "village": {"type": "string", "max_length": 100, "label": "Village"},
    "has_disability": {"type": "boolean", "label": "Person with disability"},
}
FIELD_CHOICES = [(key, spec["label"]) for key, spec in FIELD_CATALOGUE.items()]


# --- Composition ----------------------------------------------------------------


def build_effective_settings(
    country_code: str,
    workflow: str = DEFAULT_WORKFLOW,
    reference_prefix: str = "",
    reference_digits: int = DEFAULT_REFERENCE_DIGITS,
    extra_fields: Iterable[str] = (),
    required_fields: Iterable[str] = (),
) -> dict[str, Any]:
    """Compose a full settings dict from controlled choices, or raise ValidationError."""
    errors: dict[str, list[str]] = {}
    extra_fields = list(extra_fields)
    required_fields = list(required_fields)

    preset = WORKFLOWS.get(workflow)
    if preset is None:
        errors["workflow"] = [f"Unknown workflow '{workflow}'."]

    if not MIN_REFERENCE_DIGITS <= reference_digits <= MAX_REFERENCE_DIGITS:
        errors["reference_digits"] = [
            f"Must be between {MIN_REFERENCE_DIGITS} and {MAX_REFERENCE_DIGITS}."
        ]

    unknown = [name for name in extra_fields if name not in FIELD_CATALOGUE]
    if unknown:
        errors["extra_fields"] = [f"Unknown fields: {', '.join(unknown)}."]

    not_selected = [name for name in required_fields if name not in extra_fields]
    if not_selected:
        errors["required_fields"] = [
            f"Only selected fields can be required: {', '.join(not_selected)}."
        ]

    if errors:
        raise ValidationError(errors)

    return {
        "reference_pattern": reference_pattern(reference_prefix or country_code, reference_digits),
        "statuses": list(preset.statuses),
        "initial_status": preset.initial_status,
        "transitions": copy.deepcopy(preset.transitions),
        "extra_fields": {
            name: {**FIELD_CATALOGUE[name], "required": name in required_fields}
            for name in extra_fields
        },
    }
