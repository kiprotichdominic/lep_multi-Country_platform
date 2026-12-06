"""Forms shared by the admin console and the web UI."""

from django import forms

from .models import CountryConfiguration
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
