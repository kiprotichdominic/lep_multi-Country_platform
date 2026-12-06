"""Dashboard figures are database aggregates over the records the caller may see."""

import datetime
from io import StringIO

import pytest
from django.core.management import call_command

from accounts.models import User
from accounts.tests.factories import CountryAdminFactory, LEPAdminFactory, UserFactory
from countries.tests.factories import (
    CountryConfigurationFactory,
    CountryFactory,
    DistrictFactory,
    ProgramFactory,
)
from dashboards import services
from dashboards.services import consolidated_stats, country_stats
from records.tests.factories import OperationalRecordFactory

pytestmark = pytest.mark.django_db

TODAY = datetime.date(2026, 12, 6)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setattr(services, "local_today", lambda country: TODAY)


@pytest.fixture
def world():
    wes = CountryFactory(code="WES", name="Westeros")
    ess = CountryFactory(code="ESS", name="Essos")
    ult = CountryFactory(code="ULT", name="Ulthos")
    CountryConfigurationFactory(country=ult, workflow="with_review")
    cash = ProgramFactory(country=ess, code="CASH", name="Cash")
    feed = ProgramFactory(country=ess, code="FEED", name="Feeding")
    ProgramFactory(country=ess, code="IDLE", name="Idle")  # no records
    mee = DistrictFactory(country=ess, code="MEE", name="Meereen")
    DistrictFactory(country=ess, code="BRA", name="Braavos")  # no records

    def add(country, status, date, **kwargs):
        return OperationalRecordFactory(
            country=country, status=status, registration_date=date, **kwargs
        )

    for status in ["registered", "verified", "enrolled"]:
        add(wes, status, TODAY)
    add(ess, "enrolled", TODAY, program=cash, district=mee)
    add(ess, "exited", TODAY - datetime.timedelta(days=10), program=cash, district=mee)
    add(ess, "rejected", TODAY - datetime.timedelta(days=100), program=feed, district=mee)
    add(ult, "pending_review", TODAY)
    return {"WES": wes, "ESS": ess, "ULT": ult}


class TestConsolidated:
    def test_totals_are_counted_per_country_from_records(self, world):
        stats = consolidated_stats(LEPAdminFactory())

        totals = stats["totals"]
        assert (totals["countries"], totals["beneficiaries"], totals["active"]) == (3, 7, 5)
        by_code = {row["code"]: row for row in stats["countries"]}
        assert {code: row["beneficiaries"] for code, row in by_code.items()} == {
            "ESS": 3,
            "ULT": 1,
            "WES": 3,
        }

    def test_active_excludes_final_statuses_of_each_workflow(self, world):
        rows = consolidated_stats(LEPAdminFactory())["countries"]
        essos = next(row for row in rows if row["code"] == "ESS")

        assert essos["active"] == 1  # enrolled; exited and rejected are final

    def test_every_status_is_listed_with_zeros_in_workflow_order(self, world):
        stats = consolidated_stats(LEPAdminFactory())

        assert list(stats["by_status"]) == [
            "registered",
            "pending_review",
            "verified",
            "enrolled",
            "exited",
            "rejected",
        ]
        westeros = next(r for r in stats["countries"] if r["code"] == "WES")
        assert westeros["by_status"]["exited"] == 0
        assert "pending_review" not in westeros["by_status"]  # not in its workflow

    def test_date_window_limits_what_is_counted(self, world):
        stats = consolidated_stats(
            LEPAdminFactory(), date_from=TODAY - datetime.timedelta(days=30), date_to=TODAY
        )

        assert stats["totals"]["beneficiaries"] == 6  # the 100-day-old record is out
        assert stats["window"] == {
            "registered_from": TODAY - datetime.timedelta(days=30),
            "registered_to": TODAY,
        }

    def test_country_user_would_only_ever_see_their_country(self, world):
        stats = consolidated_stats(UserFactory(country=world["ESS"]))

        assert [row["code"] for row in stats["countries"]] == ["ESS"]
        assert stats["totals"]["beneficiaries"] == 3

    def test_query_count_does_not_grow_with_records(self, world, django_assert_num_queries):
        OperationalRecordFactory.create_batch(20, country=world["WES"])
        admin = LEPAdminFactory()

        with django_assert_num_queries(3):  # countries+configuration, status GROUP BY, months
            consolidated_stats(admin)


class TestCountry:
    def test_breakdowns_include_programs_and_districts_without_records(self, world):
        stats = country_stats(CountryAdminFactory(country=world["ESS"]), world["ESS"])

        assert stats["beneficiaries"] == 3
        assert stats["active"] == 1
        assert stats["by_status"] == {
            "registered": 0,
            "verified": 0,
            "enrolled": 1,
            "exited": 1,
            "rejected": 1,
        }
        assert stats["by_program"] == [
            {"code": "CASH", "name": "Cash", "count": 2},
            {"code": "FEED", "name": "Feeding", "count": 1},
            {"code": "IDLE", "name": "Idle", "count": 0},
        ]
        assert stats["by_district"] == [
            {"code": "MEE", "name": "Meereen", "count": 3},
            {"code": "BRA", "name": "Braavos", "count": 0},
        ]

    def test_last_30_days_uses_the_countrys_local_today(self, world):
        stats = country_stats(LEPAdminFactory(), world["ESS"])

        assert stats["registered_last_30_days"] == 2  # today and 10 days ago

    def test_window_applies_to_every_figure(self, world):
        stats = country_stats(
            LEPAdminFactory(), world["ESS"], date_from=TODAY - datetime.timedelta(days=50)
        )

        assert stats["beneficiaries"] == 2
        assert {row["code"]: row["count"] for row in stats["by_program"]}["FEED"] == 0

    def test_review_workflow_statuses_are_present(self, world):
        stats = country_stats(LEPAdminFactory(), world["ULT"])

        assert stats["by_status"]["pending_review"] == 1
        assert stats["active"] == 1

    def test_query_count_does_not_grow_with_records(self, world, django_assert_num_queries):
        OperationalRecordFactory.create_batch(20, country=world["ESS"])
        admin = LEPAdminFactory()
        essos = type(world["ESS"]).objects.select_related("configuration").get(pk=world["ESS"].pk)

        # statuses, programs, districts, recent/previous 30 days, months
        with django_assert_num_queries(5):
            country_stats(admin, essos)


def test_demo_data_produces_the_illustrative_figures_without_hardcoding():
    call_command("seed_demo", force=True, stdout=StringIO())

    stats = consolidated_stats(User.objects.get(username="lep_admin"))

    assert {row["name"]: row["beneficiaries"] for row in stats["countries"]} == {
        "Essos": 85,
        "Ulthos": 95,
        "Westeros": 120,
    }
    assert stats["totals"]["beneficiaries"] == 300
    assert sum(stats["by_status"].values()) == 300


class TestTrends:
    def test_month_starts_cover_twelve_months_ending_this_month(self):
        months = services.month_starts(datetime.date(2026, 3, 15))

        assert len(months) == 12
        assert months[0] == datetime.date(2025, 4, 1)
        assert months[-1] == datetime.date(2026, 3, 1)

    def test_country_trend_counts_registrations_per_month_zero_filled(self, world):
        stats = country_stats(LEPAdminFactory(), world["ESS"])

        trend = dict(zip(stats["trend"]["months"], stats["trend"]["counts"], strict=True))
        assert len(trend) == 12
        assert trend["2026-12"] == 1  # today
        assert trend["2026-11"] == 1  # 10 days ago (Nov 26)
        assert trend["2026-08"] == 1  # 100 days ago (Aug 28)
        assert sum(trend.values()) == 3

    def test_previous_30_days_supports_a_period_change(self, world):
        OperationalRecordFactory(
            country=world["ESS"], registration_date=TODAY - datetime.timedelta(days=45)
        )

        stats = country_stats(LEPAdminFactory(), world["ESS"])

        assert (stats["registered_last_30_days"], stats["registered_previous_30_days"]) == (2, 1)

    def test_consolidated_trend_has_a_series_per_country_and_a_total(self, world, monkeypatch):
        monkeypatch.setattr(
            services.timezone, "now", lambda: datetime.datetime(2026, 12, 6, tzinfo=datetime.UTC)
        )
        stats = consolidated_stats(LEPAdminFactory())

        by_code = {row["code"]: row["trend"] for row in stats["countries"]}
        assert stats["trend"]["months"][-1] == "2026-12"
        assert by_code["WES"][-1] == 3 and by_code["ESS"][-1] == 1 and by_code["ULT"][-1] == 1
        assert stats["trend"]["total"][-1] == 5
        assert stats["totals"]["registered_last_30_days"] == 6

    def test_trend_is_scoped_to_the_users_country(self, world):
        stats = consolidated_stats(UserFactory(country=world["ESS"]))

        assert [row["code"] for row in stats["countries"]] == ["ESS"]
        assert sum(stats["trend"]["total"]) == 3


class TestLatestRecords:
    def test_latest_records_are_newest_first_and_scoped(self, world):
        rows = list(services.latest_records(UserFactory(country=world["ESS"])))

        assert {r.country.code for r in rows} == {"ESS"}
        assert rows[0].registration_date >= rows[-1].registration_date

    def test_limit_and_country_filter(self, world):
        rows = list(services.latest_records(LEPAdminFactory(), world["WES"], limit=2))

        assert len(rows) == 2 and {r.country.code for r in rows} == {"WES"}
