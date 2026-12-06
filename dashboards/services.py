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
* **trend**: registrations per calendar month for the last 12 months
  (including the current one), zero-filled, oldest first.
* **registered_last_30_days / registered_previous_30_days**: the 30 days up to
  today and the 30 days before, for a period-on-period change. A country
  dashboard uses the country's local date; the consolidated (HQ) view uses UTC.
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from typing import Any

from django.db.models import Count, Q, QuerySet
from django.db.models.functions import TruncMonth
from django.utils import timezone

from countries.models import Country
from records.models import OperationalRecord
from records.services import local_today

RECENT_DAYS = 30
TREND_MONTHS = 12


def month_starts(today: datetime.date, months: int = TREND_MONTHS) -> list[datetime.date]:
    """First day of each of the last ``months`` months, oldest first, ending this month."""
    starts = []
    year, month = today.year, today.month
    for _ in range(months):
        starts.append(datetime.date(year, month, 1))
        year, month = (year - 1, 12) if month == 1 else (year, month - 1)
    return starts[::-1]


def _recent_windows(today: datetime.date) -> tuple[Q, Q]:
    since = today - datetime.timedelta(days=RECENT_DAYS - 1)
    previous_since = since - datetime.timedelta(days=RECENT_DAYS)
    recent = Q(registration_date__gte=since, registration_date__lte=today)
    previous = Q(registration_date__gte=previous_since, registration_date__lt=since)
    return recent, previous


def _monthly_counts(records: QuerySet, months: list[datetime.date], *group_by: str) -> dict:
    """{(group..., month_start): count} in one GROUP BY query."""
    rows = (
        records.filter(registration_date__gte=months[0])
        .annotate(month=TruncMonth("registration_date"))
        .values(*group_by, "month")
        .annotate(n=Count("id"))
        .order_by()
    )
    counts = {}
    for row in rows:
        month = row["month"]
        month = month.date() if isinstance(month, datetime.datetime) else month
        counts[(*(row[key] for key in group_by), month)] = row["n"]
    return counts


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


def ordered_statuses(countries: list[Country]) -> list[str]:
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

    today = timezone.now().date()
    recent, previous = _recent_windows(today)
    counts: dict[int, dict[str, int]] = defaultdict(dict)
    recent_counts: dict[int, list[int]] = defaultdict(lambda: [0, 0])
    grouped = (
        records.values("country_id", "status")
        .annotate(
            n=Count("id"),
            recent=Count("id", filter=recent),
            previous=Count("id", filter=previous),
        )
        .order_by()
    )
    for row in grouped:
        counts[row["country_id"]][row["status"]] = row["n"]
        recent_counts[row["country_id"]][0] += row["recent"]
        recent_counts[row["country_id"]][1] += row["previous"]

    months = month_starts(today)
    monthly = _monthly_counts(records, months, "country_id")

    all_statuses = ordered_statuses(countries)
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
                "registered_last_30_days": recent_counts[country.pk][0],
                "by_status": by_status,
                "trend": [monthly.get((country.pk, m), 0) for m in months],
            }
        )

    return {
        "generated_at": timezone.now(),
        "window": {"registered_from": date_from, "registered_to": date_to},
        "totals": {
            "countries": len(countries),
            "beneficiaries": total,
            "active": active_total,
            "registered_last_30_days": sum(c[0] for c in recent_counts.values()),
            "registered_previous_30_days": sum(c[1] for c in recent_counts.values()),
        },
        "by_status": overall,
        "trend": {
            "months": [m.strftime("%Y-%m") for m in months],
            "total": [sum(row["trend"][i] for row in rows) for i in range(len(months))],
        },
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

    today = local_today(country)
    recent, previous = _recent_windows(today)
    recent_counts = records.aggregate(
        recent=Count("id", filter=recent), previous=Count("id", filter=previous)
    )
    months = month_starts(today)
    monthly = _monthly_counts(records, months)
    final = _final_statuses(country)
    return {
        "generated_at": timezone.now(),
        "window": {"registered_from": date_from, "registered_to": date_to},
        "country": {"id": country.pk, "code": country.code, "name": country.name},
        "beneficiaries": sum(by_status.values()),
        "active": sum(n for status, n in by_status.items() if status not in final),
        "registered_last_30_days": recent_counts["recent"],
        "registered_previous_30_days": recent_counts["previous"],
        "by_status": by_status,
        "trend": {
            "months": [m.strftime("%Y-%m") for m in months],
            "counts": [monthly.get((m,), 0) for m in months],
        },
        "by_program": breakdown(country.programs),
        "by_district": breakdown(country.districts),
    }


def latest_records(user: Any, country: Country | None = None, limit: int = 6) -> QuerySet:
    """Most recently registered records the user may see (for dashboard tables)."""
    records = OperationalRecord.objects.for_user(user).select_related(
        "country", "district", "program"
    )
    if country is not None:
        records = records.filter(country=country)
    return records.order_by("-registration_date", "-id")[:limit]
