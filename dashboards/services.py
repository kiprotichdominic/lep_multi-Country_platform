"""Dashboard statistics, computed from operational records.

One service feeds both the REST API and the HTML dashboard, so they can never
show different numbers. Nothing is stored or hard-coded: every figure is a
database aggregate (GROUP BY ... COUNT) over the records the caller may see,
so the number of queries stays fixed however many records exist.

Definitions
-----------
* **beneficiaries**: records registered (in the optional date window).
* **active**: beneficiaries whose status still has a next step in their
  country's workflow, i.e. not in a final status such as exited or rejected.
  Derived from each country's workflow, not a hard-coded list.
* **by_status**: every status of the workflow(s) is present, with 0 when no
  record has it, so breakdowns always have the same shape.
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from typing import Any

from django.db.models import Count, Q, QuerySet
from django.utils import timezone

from countries.models import Country
from records.models import OperationalRecord
from records.services import local_today

RECENT_DAYS = 30


def _in_window(
    records: QuerySet, date_from: datetime.date | None, date_to: datetime.date | None
) -> QuerySet:
    if date_from:
        records = records.filter(registration_date__gte=date_from)
    if date_to:
        records = records.filter(registration_date__lte=date_to)
    return records


def _final_statuses(country: Country) -> set[str]:
    rules = country.get_rules()
    return {status for status in rules.statuses if not rules.allowed_transitions(status)}


def _ordered_statuses(countries: list[Country]) -> list[str]:
    """All statuses used by these countries, merged in workflow order.

    A status one country adds (e.g. pending_review) is placed right after the
    status that precedes it in that country's workflow, not at the end.
    """
    merged: list[str] = []
    for country in countries:
        previous = None
        for status in country.get_rules().statuses:
            if status not in merged:
                position = merged.index(previous) + 1 if previous in merged else len(merged)
                merged.insert(position, status)
            previous = status
    return merged


def consolidated_stats(
    user: Any,
    date_from: datetime.date | None = None,
    date_to: datetime.date | None = None,
) -> dict:
    """Totals across every country ``user`` may see (the LEP view)."""
    countries = list(
        Country.objects.for_user(user).select_related("configuration").order_by("name")
    )
    # Two independent scopes: figures are only built for visible countries, and the
    # records counted are scoped too. Either alone would keep other countries out;
    # keeping both means a future change to one cannot leak data on its own.
    records = _in_window(OperationalRecord.objects.for_user(user), date_from, date_to)

    counts: dict[int, dict[str, int]] = defaultdict(dict)
    for row in records.values("country_id", "status").annotate(n=Count("id")).order_by():
        counts[row["country_id"]][row["status"]] = row["n"]

    all_statuses = _ordered_statuses(countries)
    overall = dict.fromkeys(all_statuses, 0)
    rows, total, active_total = [], 0, 0
    for country in countries:
        by_status = dict.fromkeys(country.get_rules().statuses, 0)
        for status, n in counts.get(country.pk, {}).items():
            by_status[status] = n
            overall[status] = overall.get(status, 0) + n
        beneficiaries = sum(by_status.values())
        final = _final_statuses(country)
        active = sum(n for status, n in by_status.items() if status not in final)
        total += beneficiaries
        active_total += active
        rows.append(
            {
                "id": country.pk,
                "code": country.code,
                "name": country.name,
                "is_active": country.is_active,
                "beneficiaries": beneficiaries,
                "active": active,
                "by_status": by_status,
            }
        )

    return {
        "generated_at": timezone.now(),
        "window": {"registered_from": date_from, "registered_to": date_to},
        "totals": {"countries": len(countries), "beneficiaries": total, "active": active_total},
        "by_status": overall,
        "countries": rows,
    }


def country_stats(
    user: Any,
    country: Country,
    date_from: datetime.date | None = None,
    date_to: datetime.date | None = None,
) -> dict:
    """Operational statistics for one country the caller may see."""
    rules = country.get_rules()
    records = _in_window(
        OperationalRecord.objects.for_user(user).filter(country=country), date_from, date_to
    )
    window = Q()
    if date_from:
        window &= Q(records__registration_date__gte=date_from)
    if date_to:
        window &= Q(records__registration_date__lte=date_to)

    by_status = dict.fromkeys(rules.statuses, 0)
    for row in records.values("status").annotate(n=Count("id")).order_by():
        by_status[row["status"]] = row["n"]

    def breakdown(related_manager) -> list[dict]:
        # Every program/district is listed, including those with no records.
        rows = related_manager.annotate(count=Count("records", filter=window)).order_by(
            "-count", "name"
        )
        return [{"code": r.code, "name": r.name, "count": r.count} for r in rows]

    recent_since = local_today(country) - datetime.timedelta(days=RECENT_DAYS - 1)
    final = _final_statuses(country)
    return {
        "generated_at": timezone.now(),
        "window": {"registered_from": date_from, "registered_to": date_to},
        "country": {"id": country.pk, "code": country.code, "name": country.name},
        "beneficiaries": sum(by_status.values()),
        "active": sum(n for status, n in by_status.items() if status not in final),
        "registered_last_30_days": records.filter(registration_date__gte=recent_since).count(),
        "by_status": by_status,
        "by_program": breakdown(country.programs),
        "by_district": breakdown(country.districts),
    }
