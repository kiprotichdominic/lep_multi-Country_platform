"""Forms for the web UI. Business rules stay in the record service."""

from __future__ import annotations

import zoneinfo

from django import forms
from django.core.exceptions import ValidationError

from countries.forms import CountryConfigurationForm
from countries.models import Country
from countries.validators import reference_data_code_validator
from records import extra_fields
from records.services import local_today


class RecordForm(forms.Form):
    """Register a beneficiary in one country.

    Built per country: only that country's districts and active programs are
    offered, and its extra fields appear as typed inputs (never raw JSON).
    The record service still validates everything on save.
    """

    beneficiary_reference = forms.CharField(
        required=False,
        max_length=64,
        label="Beneficiary reference",
    )
    district = forms.ChoiceField()
    program = forms.ChoiceField()
    registration_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))

    def __init__(self, country: Country, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.country = country
        self.rules = country.get_rules()
        example = country.reference_example()
        self.fields[
            "beneficiary_reference"
        ].help_text = f"Leave blank to use the next number, or type one like {example}."
        self.fields["beneficiary_reference"].widget.attrs["placeholder"] = f"e.g. {example}"
        self.fields["district"].choices = [("", "Choose a district")] + [
            (d.code, d.name) for d in country.districts.order_by("name")
        ]
        self.fields["program"].choices = [("", "Choose a program")] + [
            (p.code, p.name) for p in country.programs.filter(is_active=True).order_by("name")
        ]
        self.fields["registration_date"].initial = local_today(country)
        self.fields.update(extra_fields.form_fields_for(self.rules))
        for field in self.fields.values():
            css = "form-select" if isinstance(field.widget, forms.Select) else "form-control"
            field.widget.attrs.setdefault("class", css)

    @property
    def extra_field_names(self) -> list[str]:
        return [name for name in self.fields if name.startswith(extra_fields.PREFIX)]

    def extra_data(self) -> dict:
        return extra_fields.extra_data_from(self.cleaned_data, self.rules)

    def add_service_errors(self, message_dict: dict[str, list[str]]) -> None:
        """Show the record service's errors on the matching inputs."""
        for field, messages in message_dict.items():
            for message in messages:
                target = field if field in self.fields else None
                if field == "extra_data":
                    target = extra_fields.error_field(message, self.rules)
                self.add_error(target, message)


# --- Countries ------------------------------------------------------------------------


def _style(form: forms.Form) -> None:
    for field in form.fields.values():
        widget = field.widget
        if isinstance(widget, (forms.RadioSelect, forms.CheckboxSelectMultiple)):
            continue
        css = "form-select" if isinstance(widget, forms.Select) else "form-control"
        widget.attrs.setdefault("class", css)


class CountryForm(forms.ModelForm):
    """A new country's identity. Codes are upper-cased before the model validators run."""

    timezone = forms.ChoiceField(
        initial="UTC",
        help_text="Used for local dates, e.g. Africa/Nairobi.",
    )

    class Meta:
        model = Country
        fields = ["name", "code", "timezone", "currency"]
        widgets = {
            "name": forms.TextInput(attrs={"placeholder": "e.g. Westeros", "autofocus": True}),
            "code": forms.TextInput(attrs={"placeholder": "e.g. WES", "maxlength": 3}),
            "currency": forms.TextInput(attrs={"placeholder": "e.g. USD", "maxlength": 3}),
        }
        help_texts = {
            "code": "Three letters. Used in beneficiary references and cannot be changed later.",
            "currency": "Three-letter code, e.g. USD.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["timezone"].choices = [
            (tz, tz) for tz in sorted(zoneinfo.available_timezones())
        ]
        _style(self)

    def clean_code(self):
        return self.cleaned_data["code"].strip().upper()

    def clean_currency(self):
        return self.cleaned_data["currency"].strip().upper()


class CountryRulesForm(CountryConfigurationForm):
    """The new country's workflow, reference format and extra fields (predefined options only)."""

    class Meta(CountryConfigurationForm.Meta):
        fields = [*CountryConfigurationForm.Meta.fields, "extra_fields", "required_fields"]
        widgets = {
            **CountryConfigurationForm.Meta.widgets,
            "reference_prefix": forms.TextInput(attrs={"placeholder": "Country code"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["workflow"].initial = self.fields["workflow"].initial or "standard"
        _style(self)

    def clean_reference_prefix(self):
        return self.cleaned_data["reference_prefix"].strip().upper()


class ReferenceDataField(forms.CharField):
    """One ``CODE, Name`` pair per line; returns a list of (code, name) tuples."""

    widget = forms.Textarea

    def __init__(self, **kwargs):
        kwargs.setdefault("required", False)
        super().__init__(**kwargs)
        self.widget.attrs["rows"] = 4

    def to_python(self, value):
        text = super().to_python(value)
        entries, errors, codes, names = [], [], set(), set()
        for number, line in enumerate(text.splitlines(), start=1):
            line = line.strip()
            if not line:
                continue
            code, sep, name = (part.strip() for part in line.partition(","))
            code = code.upper()
            if not sep or not name:
                errors.append(f"Line {number}: write it as CODE, Name.")
                continue
            try:
                reference_data_code_validator(code)
            except ValidationError:
                errors.append(f"Line {number}: code must be 2-10 letters or digits.")
                continue
            if len(name) > 100:
                errors.append(f"Line {number}: name is longer than 100 characters.")
            elif code in codes or name.lower() in names:
                errors.append(f"Line {number}: {code} or {name} is listed twice.")
            codes.add(code)
            names.add(name.lower())
            entries.append((code, name))
        if errors:
            raise ValidationError(errors)
        return entries


class CountryReferenceDataForm(forms.Form):
    """Optional starting districts and programs, so records can be registered straight away."""

    districts = ReferenceDataField(
        help_text="One per line as CODE, Name.",
        widget=forms.Textarea(attrs={"placeholder": "NAI, Nairobi\nMSA, Mombasa"}),
    )
    programs = ReferenceDataField(
        help_text="One per line as CODE, Name. Programs start active.",
        widget=forms.Textarea(attrs={"placeholder": "CASH, Cash Transfers"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style(self)
