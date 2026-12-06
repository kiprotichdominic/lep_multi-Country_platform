from django.core.exceptions import ObjectDoesNotExist
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from accounts.models import User
from countries.models import Country, District, Program
from countries.presets import DEFAULT_WORKFLOW
from records.models import OperationalRecord
from records.services import allowed_transitions_for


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


# --- Records ------------------------------------------------------------------------


class StrictFieldsMixin:
    """Reject request fields the serializer does not accept, instead of ignoring them.

    A client sending ``"status": "enrolled"`` on create, or ``"district"`` on a
    status change, must learn that it had no effect.
    """

    def to_internal_value(self, data):
        if isinstance(data, dict):
            writable = {name for name, field in self.fields.items() if not field.read_only}
            unknown = sorted(set(data) - writable)
            if unknown:
                raise serializers.ValidationError(
                    {name: ["This field cannot be set here."] for name in unknown}
                )
        return super().to_internal_value(data)


class CodeNameSerializer(serializers.Serializer):
    code = serializers.CharField(read_only=True)
    name = serializers.CharField(read_only=True)


class RecordSerializer(serializers.ModelSerializer):
    """Read representation. The public UUID is the id; the database id never leaves."""

    id = serializers.UUIDField(source="public_id", read_only=True)
    country = CountrySummarySerializer(read_only=True)
    district = CodeNameSerializer(read_only=True)
    program = CodeNameSerializer(read_only=True)
    created_by = serializers.CharField(source="created_by.username", read_only=True)

    class Meta:
        model = OperationalRecord
        fields = [
            "id",
            "beneficiary_reference",
            "country",
            "district",
            "program",
            "status",
            "registration_date",
            "extra_data",
            "rules_version",
            "created_by",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class RecordDetailSerializer(RecordSerializer):
    allowed_transitions = serializers.SerializerMethodField(
        help_text="Statuses the caller may move this record to next."
    )

    class Meta(RecordSerializer.Meta):
        fields = [*RecordSerializer.Meta.fields, "allowed_transitions"]
        read_only_fields = fields

    def get_allowed_transitions(self, record: OperationalRecord) -> list[str]:
        return list(allowed_transitions_for(self.context["request"].user, record))


class RecordCreateSerializer(StrictFieldsMixin, serializers.Serializer):
    """Input for POST /records/. Business rules are enforced by the record service."""

    beneficiary_reference = serializers.CharField(
        required=False, allow_blank=True, max_length=64, help_text="Omit to generate one."
    )
    district = serializers.CharField(max_length=10, help_text="District code in the country.")
    program = serializers.CharField(max_length=10, help_text="Program code in the country.")
    registration_date = serializers.DateField()
    extra_data = serializers.DictField(required=False, default=dict)
    country = serializers.CharField(
        required=False,
        max_length=3,
        help_text="Country code. Required for LEP Administrators; ignored for country users.",
    )


class RecordStatusSerializer(StrictFieldsMixin, serializers.Serializer):
    """Input for PATCH /records/{id}/: only the status can change."""

    status = serializers.CharField(max_length=30)


# --- Users --------------------------------------------------------------------------


class UserSerializer(serializers.ModelSerializer):
    """A colleague's account as administrators see it.

    Explicit fields only: password hash, superuser/staff flags, permissions and
    login history are never part of the API.
    """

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
            "is_active",
        ]
        read_only_fields = fields


# --- Dashboards ---------------------------------------------------------------------


class DashboardWindowSerializer(StrictFieldsMixin, serializers.Serializer):
    """Optional registration-date window for dashboard queries (?registered_from=...)."""

    registered_from = serializers.DateField(required=False)
    registered_to = serializers.DateField(required=False)
    # Pagination/format parameters are not meaningful here but harmless.
    format = serializers.CharField(required=False)

    def validate(self, attrs):
        start, end = attrs.get("registered_from"), attrs.get("registered_to")
        if start and end and start > end:
            raise serializers.ValidationError(
                {"registered_to": ["Must be on or after registered_from."]}
            )
        return attrs


class StatusCountsField(serializers.DictField):
    child = serializers.IntegerField()


class CountryTotalsSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    code = serializers.CharField()
    name = serializers.CharField()
    is_active = serializers.BooleanField()
    beneficiaries = serializers.IntegerField()
    active = serializers.IntegerField()
    registered_last_30_days = serializers.IntegerField()
    by_status = StatusCountsField()
    trend = serializers.ListField(
        child=serializers.IntegerField(), help_text="Registrations per month (see trend.months)."
    )


class WindowSerializer(serializers.Serializer):
    registered_from = serializers.DateField(allow_null=True)
    registered_to = serializers.DateField(allow_null=True)


class ConsolidatedTrendSerializer(serializers.Serializer):
    months = serializers.ListField(child=serializers.CharField(), help_text="YYYY-MM, oldest first")
    total = serializers.ListField(child=serializers.IntegerField())


class CountryTrendSerializer(serializers.Serializer):
    months = serializers.ListField(child=serializers.CharField(), help_text="YYYY-MM, oldest first")
    counts = serializers.ListField(child=serializers.IntegerField())


class ConsolidatedDashboardSerializer(serializers.Serializer):
    generated_at = serializers.DateTimeField()
    window = WindowSerializer()
    totals = serializers.DictField(child=serializers.IntegerField())
    by_status = StatusCountsField()
    trend = ConsolidatedTrendSerializer()
    countries = CountryTotalsSerializer(many=True)


class BreakdownRowSerializer(serializers.Serializer):
    code = serializers.CharField()
    name = serializers.CharField()
    count = serializers.IntegerField()


class CountryDashboardSerializer(serializers.Serializer):
    generated_at = serializers.DateTimeField()
    window = WindowSerializer()
    country = CountrySummarySerializer()
    beneficiaries = serializers.IntegerField()
    active = serializers.IntegerField()
    registered_last_30_days = serializers.IntegerField()
    registered_previous_30_days = serializers.IntegerField()
    by_status = StatusCountsField()
    trend = CountryTrendSerializer()
    by_program = BreakdownRowSerializer(many=True)
    by_district = BreakdownRowSerializer(many=True)
