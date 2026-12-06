"""
Country (tenant) scoping: the single place that decides who sees which rows.
Every model holding country data uses ``TenantScopedQuerySet`` (or a subclass),
and every view, API endpoint and dashboard builds its queryset with
``Model.objects.for_user(user)``. Isolation therefore lives in one tested place
instead of being repeated as ``.filter(country=...)`` across the codebase.

Rules:

* **LEP Administrators** see every country.
* **Country roles** see only rows of their own country.
* **Everyone else sees nothing** (fail closed): anonymous or inactive users, a
  country role without a country, or an unknown role. A gap in the rules must
  never turn into access to all countries.

Data access follows ``role``, not ``is_superuser``: superuser is a Django admin
capability, while ``role`` describes which countries a person works in.
"""

from __future__ import annotations

from typing import Any

from django.db import models


def visible_country_id(user: Any) -> int | None:
    """The single country a non-LEP user may see, or None if they may see none."""
    if not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False):
        return None
    has_country_role = getattr(user, "is_country_admin", False) or getattr(
        user, "is_country_officer", False
    )
    if not has_country_role:
        return None
    return getattr(user, "country_id", None)


def sees_all_countries(user: Any) -> bool:
    return (
        getattr(user, "is_authenticated", False)
        and getattr(user, "is_active", False)
        and getattr(user, "is_lep_admin", False)
    )


def can_access_country(user: Any, country_or_id: Any) -> bool:
    """Whether ``user`` may see data of the given country (instance or id)."""
    country_id = getattr(country_or_id, "pk", country_or_id)
    if sees_all_countries(user):
        return True
    own = visible_country_id(user)
    return own is not None and own == country_id


class TenantScopedQuerySet(models.QuerySet):
    """QuerySet whose rows belong to a country reachable through ``tenant_field``."""

    #: Lookup from this model to its Country's primary key.
    tenant_field = "country_id"

    def for_user(self, user: Any) -> TenantScopedQuerySet:
        """Rows ``user`` is allowed to see. Chainable before or after other filters."""
        if sees_all_countries(user):
            return self.all()
        country_id = visible_country_id(user)
        if country_id is None:
            return self.none()
        return self.filter(**{self.tenant_field: country_id})

    def for_country(self, country_or_id: Any) -> TenantScopedQuerySet:
        """Rows of one country (e.g. an LEP Admin drilling into Ulthos)."""
        return self.filter(**{self.tenant_field: getattr(country_or_id, "pk", country_or_id)})


class CountryQuerySet(TenantScopedQuerySet):
    """For Country itself: the tenant is the row."""

    tenant_field = "pk"
