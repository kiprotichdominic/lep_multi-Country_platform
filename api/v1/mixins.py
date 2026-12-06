"""Country scoping for API views.

Every API view over country data inherits ``CountryScopedMixin``: its queryset
always starts from ``Model.objects.for_user(request.user)``. Lists therefore
only contain visible countries, and looking up another country's object finds
nothing, so the response is 404 (not 403) and existence is not revealed.
"""

from django.db.models import QuerySet


class CountryScopedMixin:
    #: Model whose default manager provides ``for_user()`` (TenantScopedQuerySet).
    scoped_model = None

    def get_queryset(self) -> QuerySet:
        if self.scoped_model is None:
            raise NotImplementedError(f"{type(self).__name__} must set scoped_model.")
        queryset = self.scoped_model.objects.for_user(self.request.user)
        return self.refine_queryset(queryset)

    def refine_queryset(self, queryset: QuerySet) -> QuerySet:
        """Hook for select_related/prefetch/ordering. Must not widen the scope."""
        return queryset
