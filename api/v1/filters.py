"""Query-string filters for list endpoints (django-filter)."""

import django_filters
from django.db.models import Q

from accounts.models import Role, User
from countries.models import Country
from records.models import OperationalRecord


def strict_boolean_filter(**kwargs) -> django_filters.TypedChoiceFilter:
    """Accepts only "true"/"false". Anything else is a 400, never silently ignored."""
    return django_filters.TypedChoiceFilter(
        choices=[("true", "true"), ("false", "false")],
        coerce=lambda value: value == "true",
        **kwargs,
    )


class CountryFilter(django_filters.FilterSet):
    is_active = strict_boolean_filter()
    search = django_filters.CharFilter(method="filter_search", label="Name or code contains")

    class Meta:
        model = Country
        fields = ["is_active", "search"]

    def filter_search(self, queryset, name, value):
        return queryset.filter(Q(name__icontains=value) | Q(code__iexact=value))


class RecordFilter(django_filters.FilterSet):
    """Every filter narrows the caller's already-scoped records; none can widen them."""

    status = django_filters.CharFilter()
    district = django_filters.CharFilter(field_name="district__code")
    program = django_filters.CharFilter(field_name="program__code")
    country = django_filters.CharFilter(field_name="country__code")
    registered_from = django_filters.DateFilter(field_name="registration_date", lookup_expr="gte")
    registered_to = django_filters.DateFilter(field_name="registration_date", lookup_expr="lte")
    search = django_filters.CharFilter(
        field_name="beneficiary_reference",
        lookup_expr="istartswith",
        label="Reference starts with",
    )
    # Unknown ordering values are a 400, not silently ignored.
    ordering = django_filters.OrderingFilter(
        fields=["registration_date", "beneficiary_reference", "status", "created_at"]
    )

    class Meta:
        model = OperationalRecord
        fields = []


class UserFilter(django_filters.FilterSet):
    """Narrows the caller's already-scoped users."""

    role = django_filters.ChoiceFilter(choices=Role.choices)
    country = django_filters.CharFilter(field_name="country__code")
    is_active = strict_boolean_filter()
    search = django_filters.CharFilter(method="filter_search", label="Username or name contains")
    ordering = django_filters.OrderingFilter(fields=["username", "last_name", "date_joined"])

    class Meta:
        model = User
        fields = []

    def filter_search(self, queryset, name, value):
        return queryset.filter(
            Q(username__icontains=value)
            | Q(first_name__icontains=value)
            | Q(last_name__icontains=value)
        )
