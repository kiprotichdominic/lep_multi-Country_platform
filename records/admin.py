from django import forms
from django.contrib import admin
from django.core.exceptions import ValidationError

from countries.admin_scoping import TenantScopedAdminMixin

from .models import OperationalRecord
from .services import (
    allowed_transitions_for,
    change_status,
    create_record,
    next_reference,
    update_record,
    validate_record_data,
)


def status_label(status: str) -> str:
    return status.replace("_", " ").capitalize()


class OperationalRecordAdminForm(forms.ModelForm):
    """Validates through the record service, so the admin follows the API's rules."""

    #: Set per request by OperationalRecordAdmin.get_form.
    request_user = None
    #: True when the reference was left blank and must be generated on save.
    generate_reference = False

    class Meta:
        model = OperationalRecord
        fields = [
            "country",
            "beneficiary_reference",
            "district",
            "program",
            "registration_date",
            "extra_data",
            "status",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "status" in self.fields and self.instance.pk:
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
        country = self.instance.country if self.instance.pk else cleaned.get("country")
        district, program = cleaned.get("district"), cleaned.get("program")
        registration_date = cleaned.get("registration_date")
        if not (country and district and program and registration_date):
            return cleaned  # missing values are already reported on their fields
        if district.country_id != country.pk or program.country_id != country.pk:
            return cleaned  # the model's same-country check reports this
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
                extra_data=cleaned.get("extra_data"),
                instance=self.instance if self.instance.pk else None,
            )
        except ValidationError as exc:
            for field, messages in exc.message_dict.items():
                for message in messages:
                    self.add_error(field if field in self.fields else None, message)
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
    autocomplete_fields = ["district", "program"]

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        form.request_user = request.user
        return form

    def get_fields(self, request, obj=None):
        details = ["district", "program", "registration_date", "extra_data"]
        if obj is None:
            # New records get a generated reference and the workflow's initial status.
            return ["country", *details]
        return [
            "country",
            "beneficiary_reference",
            *details,
            "status",
            "public_id",
            "rules_version",
            "created_by",
            "created_at",
        ]

    def get_readonly_fields(self, request, obj=None):
        if obj is None:
            return []
        # A record never moves between countries; that would break tenant ownership.
        return ["country", "public_id", "rules_version", "created_by", "created_at"]

    def save_model(self, request, obj, form, change):
        details = {
            "beneficiary_reference": "" if form.generate_reference else obj.beneficiary_reference,
            "district_code": obj.district.code,
            "program_code": obj.program.code,
            "registration_date": obj.registration_date,
            "extra_data": obj.extra_data,
        }
        if not change:
            create_record(user=request.user, country=obj.country, instance=obj, **details)
            return
        requested_status = obj.status
        obj.status = OperationalRecord.objects.values_list("status", flat=True).get(pk=obj.pk)
        update_record(user=request.user, record=obj, **details)
        if requested_status != obj.status:
            change_status(user=request.user, record=obj, new_status=requested_status)
