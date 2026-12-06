"""Query-string filters for list endpoints (django-filter)."""

import django_filters
from django.db.models import Q

from countries.models import Country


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
