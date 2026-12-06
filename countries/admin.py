import json

from django import forms
from django.contrib import admin
from django.core.exceptions import ValidationError
from django.utils.html import format_html

from .admin_scoping import TenantScopedAdminMixin
from .models import Country, CountryConfiguration, District, Program
from .presets import FIELD_CHOICES, WORKFLOWS


class CountryConfigurationForm(forms.ModelForm):
    """Every option is predefined: radio buttons, bounded numbers and checkboxes."""

    extra_fields = forms.MultipleChoiceField(
        choices=FIELD_CHOICES,
        required=False,
        widget=forms.CheckboxSelectMultiple,
        label="Extra record fields",
        help_text="Additional information captured on every record in this country.",
    )
    required_fields = forms.MultipleChoiceField(
        choices=FIELD_CHOICES,
        required=False,
        widget=forms.CheckboxSelectMultiple,
        label="Required fields",
        help_text="Which of the selected extra fields must be filled in.",
    )

    class Meta:
        model = CountryConfiguration
        fields = ["workflow", "reference_prefix", "reference_digits"]
        widgets = {"workflow": forms.RadioSelect}
        help_texts = {"workflow": ""}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["workflow"].choices = [
            (w.key, f"{w.label}: {w.description}") for w in WORKFLOWS.values()
        ]

    def clean(self):
        cleaned = super().clean()
        selected = set(cleaned.get("extra_fields") or [])
        not_selected = [f for f in cleaned.get("required_fields") or [] if f not in selected]
        if not_selected:
            self.add_error(
                "required_fields",
                "Only selected extra fields can be required: " + ", ".join(not_selected) + ".",
            )
        return cleaned


CONFIG_FIELDSETS = [
    ("Workflow", {"fields": ["workflow"]}),
    ("Beneficiary reference format", {"fields": [("reference_prefix", "reference_digits")]}),
    ("Extra record fields", {"fields": ["extra_fields", "required_fields"]}),
]
CURRENT_RULES_FIELDSET = (
    "Current rules",
    {"classes": ["collapse"], "fields": ["version", "reference_preview", "effective_rules"]},
)


class EffectiveRulesMixin:
    @admin.display(description="Example reference")
    def reference_preview(self, obj):
        if obj is None or obj.pk is None:
            return "-"
        return obj.reference_example()

    @admin.display(description="Effective rules")
    def effective_rules(self, obj):
        """The full rule set these choices produce, so admins never work it out by hand."""
        if obj is None or obj.pk is None:
            return "-"
        try:
            rules = obj.effective_settings()
        except ValidationError as exc:
            return f"Invalid: {exc}"
        return format_html("<pre>{}</pre>", json.dumps(rules, indent=2))


class CountryConfigurationInline(TenantScopedAdminMixin, EffectiveRulesMixin, admin.StackedInline):
    """Configuration is created and edited on the country's own page."""

    model = CountryConfiguration
    form = CountryConfigurationForm
    can_delete = False
    extra = 1
    max_num = 1
    readonly_fields = ["version", "reference_preview", "effective_rules"]

    def get_fieldsets(self, request, obj=None):
        has_configuration = obj is not None and hasattr(obj, "configuration")
        if has_configuration:
            return [*CONFIG_FIELDSETS, CURRENT_RULES_FIELDSET]
        return CONFIG_FIELDSETS


class DistrictInline(TenantScopedAdminMixin, admin.TabularInline):
    model = District
    fields = ["code", "name"]
    extra = 0


class ProgramInline(TenantScopedAdminMixin, admin.TabularInline):
    model = Program
    fields = ["code", "name", "is_active"]
    extra = 0


@admin.register(Country)
class CountryAdmin(TenantScopedAdminMixin, admin.ModelAdmin):
    list_display = ["name", "code", "workflow", "is_active", "timezone", "currency"]
    list_filter = ["is_active"]
    list_select_related = ["configuration"]
    search_fields = ["name", "code"]
    readonly_fields = ["created_at", "updated_at"]
    inlines = [CountryConfigurationInline, DistrictInline, ProgramInline]

    @admin.display(description="Workflow")
    def workflow(self, obj):
        config = getattr(obj, "configuration", None)
        return WORKFLOWS[config.workflow].label if config else "Standard (default)"


@admin.register(CountryConfiguration)
class CountryConfigurationAdmin(TenantScopedAdminMixin, EffectiveRulesMixin, admin.ModelAdmin):
    """Overview of all configurations. New ones are added from the country page."""

    form = CountryConfigurationForm
    list_display = ["country", "workflow", "version", "updated_at"]
    list_filter = ["workflow"]
    list_select_related = ["country"]
    readonly_fields = ["country", "version", "reference_preview", "effective_rules"]
    fieldsets = [(None, {"fields": ["country"]}), *CONFIG_FIELDSETS, CURRENT_RULES_FIELDSET]

    def has_add_permission(self, request):
        return False


@admin.register(District)
class DistrictAdmin(TenantScopedAdminMixin, admin.ModelAdmin):
    list_display = ["name", "code", "country"]
    list_filter = ["country"]
    list_select_related = ["country"]
    search_fields = ["name", "code"]


@admin.register(Program)
class ProgramAdmin(TenantScopedAdminMixin, admin.ModelAdmin):
    list_display = ["name", "code", "country", "is_active"]
    list_filter = ["country", "is_active"]
    list_select_related = ["country"]
    search_fields = ["name", "code"]
