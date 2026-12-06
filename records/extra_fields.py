"""Form fields for a country's extra record fields.

Storage stays JSON (``OperationalRecord.extra_data``), but people never type
JSON: each catalogue field the country selected becomes a typed form field
(number, text, yes/no, date, or a choice list), with the catalogue's limits.
Used by the Django admin now and by the web UI later.

The record service remains the authority on validity; these fields only give
people the right inputs and early, field-level feedback.
"""

from __future__ import annotations

import datetime
from typing import Any

from django import forms

from countries.rules import CountryRules, ExtraFieldSpec

PREFIX = "extra__"

YES_NO_CHOICES = [("", "Choose yes or no"), ("true", "Yes"), ("false", "No")]


def field_name(name: str) -> str:
    return f"{PREFIX}{name}"


def form_fields_for(rules: CountryRules) -> dict[str, forms.Field]:
    """One form field per extra field the country selected, keyed by form name."""
    return {field_name(name): _form_field(spec) for name, spec in rules.extra_fields.items()}


def _form_field(spec: ExtraFieldSpec) -> forms.Field:
    label = spec.label or spec.name.replace("_", " ").capitalize()
    common = {"required": spec.required, "label": label}
    if spec.type == "integer":
        field = forms.IntegerField(min_value=spec.min, max_value=spec.max, **common)
        field.widget.attrs["placeholder"] = _number_hint(spec)
        return field
    if spec.type == "boolean":
        # A plain checkbox cannot tell "No" from "not answered", so use Yes/No.
        return forms.TypedChoiceField(
            choices=YES_NO_CHOICES,
            coerce=lambda value: value == "true",
            empty_value=None,
            **common,
        )
    if spec.type == "date":
        # Native date inputs show their own format hint; placeholders are ignored.
        return forms.DateField(widget=forms.DateInput(attrs={"type": "date"}), **common)
    if spec.choices:
        choose = ("", f"Choose {label.lower()}")
        return forms.ChoiceField(choices=[choose, *[(c, c) for c in spec.choices]], **common)
    field = forms.CharField(max_length=spec.max_length, **common)
    field.widget.attrs["placeholder"] = f"Enter {label.lower()}"
    return field


def _number_hint(spec: ExtraFieldSpec) -> str:
    if spec.min is not None and spec.max is not None:
        return f"{spec.min}–{spec.max}"
    if spec.min is not None:
        return f"{spec.min} or more"
    if spec.max is not None:
        return f"Up to {spec.max}"
    return "Enter a number"


def initial_values(extra_data: dict[str, Any] | None) -> dict[str, Any]:
    """Stored JSON values -> initial values for the form fields."""
    initial = {}
    for name, value in (extra_data or {}).items():
        if isinstance(value, bool):
            value = "true" if value else "false"
        initial[field_name(name)] = value
    return initial


def extra_data_from(cleaned_data: dict[str, Any], rules: CountryRules) -> dict[str, Any]:
    """Cleaned form values -> the JSON stored on the record (blanks left out)."""
    data = {}
    for name in rules.extra_fields:
        value = cleaned_data.get(field_name(name))
        if value is None or value == "":
            continue
        if isinstance(value, datetime.date):
            value = value.isoformat()
        data[name] = value
    return data


def error_field(message: str, rules: CountryRules) -> str | None:
    """Form field a service error like 'household_size: ...' belongs to."""
    name = message.split(":", 1)[0].strip()
    return field_name(name) if name in rules.extra_fields else None
