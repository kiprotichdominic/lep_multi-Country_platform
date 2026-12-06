from django import forms
from django.contrib import admin
from django.core.exceptions import ObjectDoesNotExist

from countries.admin_scoping import TenantScopedAdminMixin

from .models import OperationalRecord


def status_label(status: str) -> str:
    return status.replace("_", " ").capitalize()


class OperationalRecordAdminForm(forms.ModelForm):
    """Status is a dropdown of only the moves the record's country workflow allows."""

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
            rules = self.instance.country.get_rules()
            current = self.instance.status
            allowed = rules.allowed_transitions(current)
            self.fields["status"] = forms.ChoiceField(
                label="Status",
                choices=[(current, f"{status_label(current)} (current)")]
                + [(status, status_label(status)) for status in allowed],
                help_text=(
                    "Only the next steps allowed by this country's workflow are offered."
                    if allowed
                    else "This is a final status in this country's workflow."
                ),
            )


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

    def get_fields(self, request, obj=None):
        fields = [
            "country",
            "beneficiary_reference",
            "district",
            "program",
            "registration_date",
            "extra_data",
        ]
        if obj is None:
            # New records always start in the workflow's initial status.
            return fields
        return [*fields, "status", "public_id", "rules_version", "created_by", "created_at"]

    def get_readonly_fields(self, request, obj=None):
        if obj is None:
            return []
        # A record never moves between countries; that would break tenant ownership.
        return ["country", "public_id", "rules_version", "created_by", "created_at"]

    def save_model(self, request, obj, form, change):
        if not change:
            obj.created_by = request.user
            obj.status = obj.country.get_rules().initial_status
            try:
                obj.rules_version = obj.country.configuration.version
            except ObjectDoesNotExist:
                obj.rules_version = 1
        super().save_model(request, obj, form, change)
