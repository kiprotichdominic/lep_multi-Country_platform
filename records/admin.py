from django import forms
from django.contrib import admin
from django.core.exceptions import ValidationError
from django.template.response import TemplateResponse

from countries.admin_scoping import TenantScopedAdminMixin
from countries.models import Country

from . import extra_fields
from .models import OperationalRecord
from .services import (
    allowed_transitions_for,
    change_status,
    create_record,
    next_reference,
    update_record,
    validate_record_data,
)

DETAIL_FIELDS = ["district", "program", "registration_date"]
RECORD_INFO_FIELDS = ["public_id", "rules_version", "created_by", "created_at"]


def status_label(status: str) -> str:
    return status.replace("_", " ").capitalize()


class OperationalRecordAdminForm(forms.ModelForm):
    """Country-aware record form that validates through the record service.

    The admin builds a subclass per request with ``country`` set and one typed
    field per extra field that country collects (see records.extra_fields), so
    nobody edits ``extra_data`` as raw JSON.
    """

    #: Set per request by OperationalRecordAdmin.get_form.
    request_user = None
    country: Country | None = None
    #: True when the reference must be generated on save (always, on add).
    generate_reference = False

    class Meta:
        model = OperationalRecord
        fields = ["country", "beneficiary_reference", *DETAIL_FIELDS, "status"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.cleaned_extra_data = {}
        if self.country is not None:
            self._limit_choices_to_country()
            if self.instance.pk:
                self.initial.update(extra_fields.initial_values(self.instance.extra_data))
        if "status" in self.fields and self.instance.pk:
            self._build_status_choices()

    def _limit_choices_to_country(self):
        if "country" in self.fields:
            # Chosen on the previous step; fixed here so extra fields stay consistent.
            self.fields["country"].initial = self.country.pk
            self.fields["country"].disabled = True
        self.fields["district"].queryset = self.country.districts.all()
        programs = self.country.programs.all()
        if not self.instance.pk:
            programs = programs.filter(is_active=True)
        self.fields["program"].queryset = programs

    def _build_status_choices(self):
        current = self.instance.status
        allowed = allowed_transitions_for(self.request_user, self.instance)
        self.fields["status"] = forms.ChoiceField(
            label="Status",
            choices=[(current, f"{status_label(current)} (current)")]
            + [(status, status_label(status)) for status in allowed],
            help_text=(
                "Only the next steps allowed by this country's workflow are offered."
                if allowed
                else "No further status changes are available."
            ),
        )

    def clean(self):
        cleaned = super().clean()
        country = self.country
        district, program = cleaned.get("district"), cleaned.get("program")
        registration_date = cleaned.get("registration_date")
        if not (country and district and program and registration_date):
            return cleaned  # missing values are already reported on their fields

        rules = country.get_rules()
        self.cleaned_extra_data = extra_fields.extra_data_from(cleaned, rules)

        if self.instance.pk:
            reference = (cleaned.get("beneficiary_reference") or "").strip()
        else:
            # The add form has no reference field: one is always generated. Validate
            # with the number that would be used now; the service picks a fresh one
            # on save in case another record takes it meanwhile.
            try:
                reference = next_reference(country)
            except ValidationError as exc:
                self.add_error(None, exc.message_dict["beneficiary_reference"])
                return cleaned
            self.generate_reference = True

        try:
            validate_record_data(
                country,
                beneficiary_reference=reference,
                district_code=district.code,
                program_code=program.code,
                registration_date=registration_date,
                extra_data=self.cleaned_extra_data,
                instance=self.instance if self.instance.pk else None,
            )
        except ValidationError as exc:
            for field, messages in exc.message_dict.items():
                for message in messages:
                    target = field if field in self.fields else None
                    if field == "extra_data":
                        target = extra_fields.error_field(message, rules)
                    self.add_error(target, message)
        return cleaned

    def validate_unique(self):
        # Uniqueness is checked by the record service with a country-specific
        # message (and enforced by the database); skip Django's duplicate check.
        pass


@admin.register(OperationalRecord)
class OperationalRecordAdmin(TenantScopedAdminMixin, admin.ModelAdmin):
    """Platform-operator view. Country users work through the API and web UI."""

    form = OperationalRecordAdminForm
    list_display = [
        "beneficiary_reference",
        "country",
        "district",
        "program",
        "status",
        "registration_date",
    ]
    list_filter = ["country", "status", "program"]
    list_select_related = ["country", "district", "program"]
    search_fields = ["beneficiary_reference", "public_id"]
    date_hierarchy = "registration_date"
    choose_country_template = "admin/records/operationalrecord/choose_country.html"

    # --- Which country the form is for -------------------------------------------

    def requested_country(self, request) -> Country | None:
        """On add: the country picked on the first step (?country=<id>), if visible."""
        country_id = request.GET.get("country", "")
        if not country_id.isdigit():
            return None
        return Country.objects.for_user(request.user).filter(pk=country_id).first()

    def form_country(self, request, obj=None) -> Country | None:
        return obj.country if obj is not None else self.requested_country(request)

    def add_view(self, request, form_url="", extra_context=None):
        if self.requested_country(request) is None:
            return self.choose_country_view(request)
        return super().add_view(request, form_url, extra_context)

    def choose_country_view(self, request):
        """Step 1 of adding a record: the country decides which fields apply."""
        context = {
            **self.admin_site.each_context(request),
            "title": "Add operational record: choose a country",
            "opts": self.model._meta,
            "countries": Country.objects.for_user(request.user).filter(is_active=True),
        }
        return TemplateResponse(request, self.choose_country_template, context)

    # --- Form and layout -----------------------------------------------------------

    def get_form(self, request, obj=None, change=False, **kwargs):
        country = self.form_country(request, obj)
        declared = extra_fields.form_fields_for(country.get_rules()) if country else {}
        kwargs["form"] = type(
            "OperationalRecordCountryForm",
            (self.form,),
            {**declared, "country": country, "request_user": request.user},
        )
        return super().get_form(request, obj, change=change, **kwargs)

    def get_fieldsets(self, request, obj=None):
        country = self.form_country(request, obj)
        extra = list(extra_fields.form_fields_for(country.get_rules())) if country else []
        if obj is None:
            # New records get a generated reference and the workflow's initial status.
            fieldsets = [(None, {"fields": ["country", *DETAIL_FIELDS]})]
        else:
            fieldsets = [
                (None, {"fields": ["country", "beneficiary_reference", *DETAIL_FIELDS, "status"]})
            ]
        if extra:
            fieldsets.append((f"{country.name} fields", {"fields": extra}))
        if obj is not None:
            fieldsets.append(
                ("Record details", {"classes": ["collapse"], "fields": RECORD_INFO_FIELDS})
            )
        return fieldsets

    def get_readonly_fields(self, request, obj=None):
        if obj is None:
            return []
        # A record never moves between countries; that would break tenant ownership.
        return ["country", *RECORD_INFO_FIELDS]

    # --- Saving goes through the record service ------------------------------------

    def save_model(self, request, obj, form, change):
        details = {
            "beneficiary_reference": "" if form.generate_reference else obj.beneficiary_reference,
            "district_code": obj.district.code,
            "program_code": obj.program.code,
            "registration_date": obj.registration_date,
            "extra_data": form.cleaned_extra_data,
        }
        if not change:
            create_record(user=request.user, country=form.country, instance=obj, **details)
            return
        requested_status = obj.status
        obj.status = OperationalRecord.objects.values_list("status", flat=True).get(pk=obj.pk)
        update_record(user=request.user, record=obj, **details)
        if requested_status != obj.status:
            change_status(user=request.user, record=obj, new_status=requested_status)
