"""Forms for the web UI. Business rules stay in the record service."""

from __future__ import annotations

import zoneinfo

from django import forms
from django.core.exceptions import ValidationError

from countries.forms import CountryConfigurationForm
from countries.models import Country, District, Program
from countries.presets import MAX_REFERENCE_DIGITS, MIN_REFERENCE_DIGITS, WORKFLOWS
from records import extra_fields
from records.services import local_today

# Continent/ocean prefixes of canonical IANA zones. Everything else in the
# database (Etc/GMT+3, US/Pacific, Cuba, ...) is a legacy alias.
_TZ_REGIONS = (
    "Africa",
    "America",
    "Antarctica",
    "Asia",
    "Atlantic",
    "Australia",
    "Europe",
    "Indian",
    "Pacific",
)


def _timezone_choices(current: str | None = None) -> list:
    """Timezones grouped by region, labelled by city ("Africa" > "Nairobi").

    Legacy aliases are left out, except the one already saved on the country,
    so editing never silently drops a valid existing value.
    """
    groups: dict[str, list[tuple[str, str]]] = {region: [] for region in _TZ_REGIONS}
    other: list[tuple[str, str]] = []
    for tz in sorted(zoneinfo.available_timezones()):
        region, _, city = tz.partition("/")
        if region in groups and city:
            groups[region].append((tz, city.replace("_", " ").replace("/", " / ")))
        elif tz == current and tz != "UTC":
            other.append((tz, tz))
    choices: list = [("UTC", "UTC")]
    choices += [(region, zones) for region, zones in groups.items() if zones]
    if other:
        choices.append(("Other", other))
    return choices


class RecordForm(forms.Form):
    """Register a beneficiary in one country.

    Built per country: only that country's districts and active programs are
    offered, and its extra fields appear as typed inputs (never raw JSON).
    The beneficiary reference is not asked for: the next number is assigned.
    The record service still validates everything on save.
    """

    district = forms.ChoiceField()
    program = forms.ChoiceField()
    registration_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))

    def __init__(self, country: Country, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.country = country
        self.rules = country.get_rules()
        self.fields["district"].choices = [("", "Choose a district")] + [
            (d.code, d.name) for d in country.districts.order_by("name")
        ]
        self.fields["program"].choices = [("", "Choose a program")] + [
            (p.code, p.name) for p in country.programs.filter(is_active=True).order_by("name")
        ]
        today = local_today(country)
        self.fields["registration_date"].initial = today
        self.fields.update(extra_fields.form_fields_for(self.rules))
        for field in self.fields.values():
            css = "form-select" if isinstance(field.widget, forms.Select) else "form-control"
            field.widget.attrs.setdefault("class", css)
            # Registration dates and dates of birth can't be in the future: the
            # date picker greys out days after the country's today.
            if isinstance(field, forms.DateField):
                field.widget.attrs["max"] = today.isoformat()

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
    """A country's identity. Codes are upper-cased before the model validators run.

    The code is fixed once the country exists: it is part of every beneficiary
    reference already issued.
    """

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
        self.fields["timezone"].choices = _timezone_choices(self.instance.timezone)
        if self.instance.pk is not None:
            code = self.fields["code"]
            code.disabled = True
            code.help_text = "Fixed: it is part of every reference already issued."
            self.fields["name"].widget.attrs.pop("autofocus", None)
        _style(self)

    def clean_code(self):
        if self.fields["code"].disabled:
            return self.instance.code
        return self.cleaned_data["code"].strip().upper()

    def clean_currency(self):
        return self.cleaned_data["currency"].strip().upper()


class CountryRulesForm(CountryConfigurationForm):
    """A country's workflow, reference format and extra fields (predefined options only).

    When the country already has records, a workflow that drops a status some of
    them are in is refused: those records could never move again.
    """

    class Meta(CountryConfigurationForm.Meta):
        fields = [*CountryConfigurationForm.Meta.fields, "extra_fields", "required_fields"]
        widgets = {
            **CountryConfigurationForm.Meta.widgets,
            "reference_prefix": forms.TextInput(attrs={"placeholder": "Country code"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The model field is a PositiveSmallIntegerField, whose form field brings
        # min_value=0 and renders min="0"; set the real bounds on the form field.
        digits = self.fields["reference_digits"]
        digits.min_value, digits.max_value = MIN_REFERENCE_DIGITS, MAX_REFERENCE_DIGITS
        digits.widget.attrs.update(min=MIN_REFERENCE_DIGITS, max=MAX_REFERENCE_DIGITS)
        self.fields["workflow"].initial = self.fields["workflow"].initial or "standard"
        _style(self)

    def clean_reference_prefix(self):
        return self.cleaned_data["reference_prefix"].strip().upper()

    def clean_workflow(self):
        workflow = self.cleaned_data["workflow"]
        country = self.instance.country
        if country.pk is None or workflow not in WORKFLOWS:
            return workflow
        stranded = sorted(
            country.records.exclude(status__in=WORKFLOWS[workflow].statuses)
            .values_list("status", flat=True)
            .distinct()
        )
        if stranded:
            raise ValidationError(
                f"{WORKFLOWS[workflow].label} has no "
                + ", ".join(s.replace("_", " ") for s in stranded)
                + " status, and records in this country are in it. Move them first."
            )
        return workflow


class ReferenceDataRowForm(forms.ModelForm):
    """One district or program row. Codes are fixed once saved: API clients send them."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["code"].widget.attrs.update(placeholder="Code", maxlength=10)
        self.fields["name"].widget.attrs.update(placeholder="Name")
        if self.instance.pk is not None:
            self.fields["code"].disabled = True
        _style(self)
        if "is_active" in self.fields:
            self.fields["is_active"].widget.attrs["class"] = "form-check-input"
            self.fields["is_active"].help_text = ""  # Not shown in the row.

    def clean_code(self):
        if self.fields["code"].disabled:
            return self.instance.code
        return self.cleaned_data["code"].strip().upper()

    def clean_name(self):
        return self.cleaned_data["name"].strip()


class BaseReferenceDataFormSet(forms.BaseModelFormSet):
    """All of one country's districts (or programs), plus rows being added.

    Every row of the country is in the formset, so codes and names can be checked
    for clashes here, where the error can be shown, instead of in the database.
    Rows that records use cannot be removed.
    """

    noun = "row"

    def _removed(self) -> list:
        # Not self.deleted_forms: that is empty while any row is invalid.
        return [form for form in self.forms if self._should_delete_form(form)]

    def clean(self):
        super().clean()
        removed = self._removed()
        for form in removed:
            if form.instance.pk is not None and form.instance.records.exists():
                raise ValidationError(
                    f"{form.instance.name} is used by records, so it cannot be removed."
                )
        seen_codes, seen_names = set(), set()
        for form in self.forms:
            if form in removed or (not form.has_changed() and form.instance.pk is None):
                continue
            code, name = form.cleaned_data.get("code"), form.cleaned_data.get("name")
            if code and code in seen_codes:
                form.add_error("code", f"Another {self.noun} already uses {code}.")
            if name and name.lower() in seen_names:
                form.add_error("name", f"Another {self.noun} is already called {name}.")
            seen_codes.add(code)
            seen_names.add((name or "").lower())

    @property
    def kept_count(self) -> int:
        """Rows that will exist after saving."""
        removed = self._removed()
        return sum(
            1
            for form in self.forms
            if form not in removed and (form.instance.pk or form.has_changed())
        )


class DistrictFormSet(BaseReferenceDataFormSet):
    noun = "district"


class ProgramFormSet(BaseReferenceDataFormSet):
    noun = "program"


district_formset = forms.modelformset_factory(
    District,
    form=ReferenceDataRowForm,
    formset=DistrictFormSet,
    fields=["code", "name"],
    extra=0,
    can_delete=True,
)
program_formset = forms.modelformset_factory(
    Program,
    form=ReferenceDataRowForm,
    formset=ProgramFormSet,
    fields=["code", "name", "is_active"],
    extra=0,
    can_delete=True,
)
