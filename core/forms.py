"""Forms for the web UI. Business rules stay in the record service."""

from __future__ import annotations

import zoneinfo

from django import forms
from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError
from django.db.models import Q

from accounts.models import COUNTRY_ROLES, Role, User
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
    for tz in sorted(zoneinfo.available_timezones()):
        region, _, city = tz.partition("/")
        if region in groups and city:
            groups[region].append((tz, city.replace("_", " ").replace("/", " / ")))
    choices: list = [("UTC", "UTC")]
    choices += [(region, zones) for region, zones in groups.items() if zones]
    # The saved value is kept even when this host's tzdata no longer lists it
    # (e.g. Ubuntu 24.04 moved legacy aliases like US/Pacific to tzdata-legacy).
    listed = {tz for _, zones in choices[1:] for tz, _ in zones}
    if current and current != "UTC" and current not in listed:
        choices.append(("Other", [(current, current)]))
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


class ReferenceDataAddForm(forms.ModelForm):
    """Add one district or program to a country, from its detail page.

    The country is fixed by the page, so codes and names are checked against
    that country's existing rows here, where the error can be shown.
    """

    noun = "row"

    def __init__(self, country: Country, *args, **kwargs):
        kwargs.setdefault("instance", self._meta.model(country=country))
        super().__init__(*args, **kwargs)
        self.country = country
        self.fields["code"].widget.attrs.update(maxlength=10, autocomplete="off")
        self.fields["code"].help_text = "Up to 10 letters or digits. Fixed once saved."
        _style(self)

    def clean_code(self):
        code = self.cleaned_data["code"].strip().upper()
        if self._meta.model.objects.filter(country=self.country, code=code).exists():
            raise ValidationError(f"Another {self.noun} already uses {code}.")
        return code

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if self._meta.model.objects.filter(country=self.country, name__iexact=name).exists():
            raise ValidationError(f"Another {self.noun} is already called {name}.")
        return name


class DistrictAddForm(ReferenceDataAddForm):
    noun = "district"

    class Meta:
        model = District
        fields = ["name", "code"]


class ProgramAddForm(ReferenceDataAddForm):
    noun = "program"

    class Meta:
        model = Program
        fields = ["name", "code"]


# --- Users ----------------------------------------------------------------------------


class UserAccountForm(forms.ModelForm):
    """Add or edit an account from the web UI.

    The choices are limited by who is editing, so the form can never hand out
    more access than the editor has:

    * Country Administrators manage Country Admins and Officers of their own
      country only; the country is always theirs and is not asked for.
    * Nobody changes their own role or country, so no one can lock themselves out.

    Admin-console flags (staff, superuser, groups) stay in the admin console.
    The password is required for a new account and optional when editing.
    """

    password1 = forms.CharField(
        label="Password",
        strip=False,
        required=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )
    password2 = forms.CharField(
        label="Confirm password",
        strip=False,
        required=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    class Meta:
        model = User
        fields = ["first_name", "last_name", "username", "email", "role", "country"]
        widgets = {"username": forms.TextInput(attrs={"autocomplete": "off"})}

    def __init__(self, editor: User, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.editor = editor
        self.is_new = self.instance.pk is None
        allowed = (
            Role.choices
            if editor.is_lep_admin
            else [(role.value, role.label) for role in COUNTRY_ROLES]
        )
        self.fields["role"].choices = [("", "Choose a role"), *allowed]
        if editor.is_lep_admin:
            country = self.fields["country"]
            # Active countries, plus the account's own even if it was deactivated.
            country.queryset = (
                Country.objects.for_user(editor)
                .filter(Q(is_active=True) | Q(pk=self.instance.country_id))
                .order_by("name")
            )
            country.empty_label = "Choose a country"
            country.help_text = "Required for country roles."
        else:
            del self.fields["country"]
            self.instance.country = editor.country
        if self.instance.pk is not None and self.instance.pk == editor.pk:
            for name in ("role", "country"):
                if name in self.fields:
                    self.fields[name].disabled = True
            self.fields["role"].help_text = "You can't change your own role."
        if self.is_new:
            self.fields["password1"].required = self.fields["password2"].required = True
        else:
            self.fields["password1"].label = "New password"
            self.fields["password2"].label = "Confirm new password"
            self.fields["password1"].help_text = "Leave both empty to keep the current password."
        if self.is_new:
            self.fields["first_name"].widget.attrs["autofocus"] = True
        _style(self)

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        taken = User.objects.filter(username__iexact=username).exclude(pk=self.instance.pk)
        if taken.exists():
            raise ValidationError("That username is already taken.")
        return username

    def clean(self):
        cleaned = super().clean()
        role = cleaned.get("role")
        if "country" in self.fields:
            if role == Role.LEP_ADMIN:
                cleaned["country"] = None  # LEP Administrators belong to no country.
            elif role in COUNTRY_ROLES and cleaned.get("country") is None:
                self.add_error("country", "Choose the country this person works in.")
        password1, password2 = cleaned.get("password1"), cleaned.get("password2")
        if (password1 or password2) and password1 != password2:
            self.add_error("password2", "The two passwords don't match.")
        return cleaned

    def _post_clean(self):
        # Validate the password once the instance has the typed username and email,
        # so "too similar to the username" is caught.
        super()._post_clean()
        password = self.cleaned_data.get("password1")
        if password and not self.has_error("password2"):
            try:
                password_validation.validate_password(password, self.instance)
            except ValidationError as error:
                self.add_error("password1", error)

    def save(self, commit=True):
        account = super().save(commit=False)
        if self.cleaned_data.get("password1"):
            account.set_password(self.cleaned_data["password1"])
        if commit:
            account.save()
        return account
