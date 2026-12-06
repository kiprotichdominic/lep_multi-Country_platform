from django.core.exceptions import ObjectDoesNotExist
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from accounts.models import User
from countries.models import Country, District, Program
from countries.presets import DEFAULT_WORKFLOW


class CountrySummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = Country
        fields = ["id", "code", "name"]


class CurrentUserSerializer(serializers.ModelSerializer):
    """The authenticated user's own profile. Fields are listed explicitly so
    password hashes, permissions and superuser flags can never leak."""

    country = CountrySummarySerializer(read_only=True)
    role_display = serializers.CharField(source="get_role_display", read_only=True)

    class Meta:
        model = User
        fields = [
            "id",
            "username",
            "first_name",
            "last_name",
            "email",
            "role",
            "role_display",
            "country",
        ]
        read_only_fields = fields


# --- Countries ----------------------------------------------------------------------


class CountryListSerializer(serializers.ModelSerializer):
    class Meta:
        model = Country
        fields = ["id", "code", "name", "is_active"]
        read_only_fields = fields


class DistrictSerializer(serializers.ModelSerializer):
    class Meta:
        model = District
        fields = ["code", "name"]
        read_only_fields = fields


class ProgramSerializer(serializers.ModelSerializer):
    class Meta:
        model = Program
        fields = ["code", "name", "is_active"]
        read_only_fields = fields


class CountryDetailSerializer(serializers.ModelSerializer):
    """A country plus the rules a client needs to create valid records there."""

    configuration = serializers.SerializerMethodField()
    districts = DistrictSerializer(many=True, read_only=True)
    programs = ProgramSerializer(many=True, read_only=True)

    class Meta:
        model = Country
        fields = [
            "id",
            "code",
            "name",
            "is_active",
            "timezone",
            "currency",
            "configuration",
            "districts",
            "programs",
        ]
        read_only_fields = fields

    @extend_schema_field(
        {
            "type": "object",
            "properties": {
                "workflow": {"type": "string"},
                "version": {"type": "integer"},
                "reference_pattern": {"type": "string"},
                "reference_example": {"type": "string"},
                "statuses": {"type": "array", "items": {"type": "string"}},
                "initial_status": {"type": "string"},
                "transitions": {"type": "object"},
                "extra_fields": {"type": "object"},
            },
        }
    )
    def get_configuration(self, country: Country) -> dict:
        rules = country.get_rules()
        try:
            config = country.configuration
            workflow, version = config.workflow, config.version
        except ObjectDoesNotExist:
            workflow, version = DEFAULT_WORKFLOW, 1
        return {
            "workflow": workflow,
            "version": version,
            "reference_pattern": rules.reference_pattern,
            "reference_example": country.reference_example(),
            "statuses": list(rules.statuses),
            "initial_status": rules.initial_status,
            "transitions": {status: list(nxt) for status, nxt in rules.transitions.items()},
            "extra_fields": {
                name: {
                    key: value
                    for key, value in {
                        "type": spec.type,
                        "label": spec.label,
                        "required": spec.required,
                        "min": spec.min,
                        "max": spec.max,
                        "max_length": spec.max_length,
                        "choices": list(spec.choices) or None,
                    }.items()
                    if value is not None
                }
                for name, spec in rules.extra_fields.items()
            },
        }
