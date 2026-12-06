"""Forms for the web UI. Business rules stay in the record service."""

from __future__ import annotations

from django import forms

from countries.models import Country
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
