"""Web UI: same scoping, services and rules as the API, rendered as pages."""

import datetime

import pytest
from django.urls import reverse

from accounts.tests.factories import CountryAdminFactory, LEPAdminFactory, UserFactory
from countries.tests.factories import (
    CountryConfigurationFactory,
    CountryFactory,
    DistrictFactory,
    ProgramFactory,
)
from records.models import OperationalRecord
from records.tests.factories import OperationalRecordFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def world():
    wes = CountryFactory(code="WES", name="Westeros", timezone="UTC")
    ess = CountryFactory(code="ESS", name="Essos", timezone="UTC")
    for country, district in [(wes, "WIN"), (ess, "MEE")]:
        DistrictFactory(country=country, code=district, name=f"{district} district")
        ProgramFactory(country=country, code="CASH", name="Cash Transfers")
    OperationalRecordFactory.create_batch(3, country=wes)
    OperationalRecordFactory.create_batch(2, country=ess, status="verified")
    return {"WES": wes, "ESS": ess, "officer": UserFactory(country=ess, username="essos_officer")}


def login(client, user):
    client.force_login(user)
    return client


def page_text(response) -> str:
    return response.content.decode()


class TestAccess:
    @pytest.mark.parametrize("name", ["dashboard", "record_list", "record_create", "user_list"])
    def test_pages_require_login(self, client, name):
        response = client.get(reverse(name))

        assert response.status_code == 302
        assert reverse("login") in response["Location"]

    def test_officer_cannot_open_users_page(self, client, world):
        response = login(client, world["officer"]).get(reverse("user_list"))

        assert response.status_code == 403
        assert "Not allowed" in page_text(response)

    def test_navigation_matches_the_role(self, client, world):
        officer_nav = page_text(login(client, world["officer"]).get(reverse("dashboard")))
        hq = LEPAdminFactory(is_staff=True)
        admin_nav = page_text(login(client, hq).get(reverse("dashboard")))

        assert reverse("user_list") not in officer_nav and "Essos" in officer_nav
        assert reverse("user_list") in admin_nav and "HQ · all countries" not in admin_nav
        assert reverse("admin:index") in admin_nav

    def test_unknown_page_uses_the_404_template(self, client, world):
        response = login(client, world["officer"]).get("/no-such-page/")

        assert response.status_code == 404
        assert "We couldn't find that page or record." in page_text(response)


class TestDashboards:
    def test_lep_admin_sees_consolidated_figures_from_records(self, client, world):
        text = page_text(login(client, LEPAdminFactory()).get(reverse("dashboard")))

        assert "Consolidated overview" in text
        assert ">5<" in text  # 3 + 2, counted from records

    def test_figures_follow_the_data(self, client, world):
        admin = LEPAdminFactory()
        OperationalRecordFactory(country=world["ESS"])

        response = login(client, admin).get(reverse("dashboard"))

        assert response.context["stats"]["totals"]["beneficiaries"] == 6

    def test_country_user_lands_on_their_country_dashboard(self, client, world):
        response = login(client, world["officer"]).get(reverse("dashboard"))

        assert response.context["country"] == world["ESS"]
        assert response.context["stats"]["beneficiaries"] == 2

    def test_other_countrys_dashboard_is_404(self, client, world):
        url = reverse("country_dashboard", args=[world["WES"].pk])

        assert login(client, world["officer"]).get(url).status_code == 404


class TestRecordList:
    def test_list_is_scoped_to_the_users_country(self, client, world):
        page = login(client, world["officer"]).get(reverse("record_list")).context["page"]

        assert {r.country.code for r in page} == {"ESS"}
        assert page.paginator.count == 2

    def test_filters_reuse_the_api_rules(self, client, world):
        api = login(client, LEPAdminFactory())

        by_country = api.get(reverse("record_list"), {"country": "WES"}).context["page"]
        by_status = api.get(reverse("record_list"), {"status": "verified"}).context["page"]

        assert by_country.paginator.count == 3
        assert {r.status for r in by_status} == {"verified"}

    def test_invalid_filter_shows_an_error_and_no_rows(self, client, world):
        response = login(client, world["officer"]).get(
            reverse("record_list"), {"registered_from": "not-a-date"}
        )

        assert response.context["page"].paginator.count == 0
        assert "Some filters were not valid" in page_text(response)

    def test_country_filter_cannot_widen_scope(self, client, world):
        page = (
            login(client, world["officer"])
            .get(reverse("record_list"), {"country": "WES"})
            .context["page"]
        )

        assert page.paginator.count == 0


class TestCreateRecord:
    def payload(self, **overrides):
        data = {"district": "MEE", "program": "CASH", "registration_date": "2026-01-01"}
        data.update(overrides)
        return data

    def test_officer_registers_in_own_country(self, client, world):
        response = login(client, world["officer"]).post(reverse("record_create"), self.payload())

        record = OperationalRecord.objects.latest("id")
        assert response.status_code == 302
        assert response["Location"] == reverse("record_detail", args=[record.public_id])
        assert record.country == world["ESS"]
        assert record.beneficiary_reference.startswith("ESS-")
        assert record.status == "registered"

    def test_form_offers_only_own_country_choices(self, client, world):
        form = login(client, world["officer"]).get(reverse("record_create")).context["form"]

        offered = {code for code, _ in form.fields["district"].choices if code}
        assert offered == set(world["ESS"].districts.values_list("code", flat=True))
        assert "WIN" not in offered

    def test_lep_admin_picks_the_country_on_the_form(self, client, world):
        api = login(client, LEPAdminFactory())

        response = api.get(reverse("record_create"), {"country": world["WES"].pk})

        assert response.context["country"] == world["WES"]
        assert set(response.context["countries"]) == {world["ESS"], world["WES"]}
        offered = {code for code, _ in response.context["form"].fields["district"].choices if code}
        assert offered == set(world["WES"].districts.values_list("code", flat=True))

    def test_lep_admin_starts_on_first_country_then_last_used(self, client, world):
        api = login(client, LEPAdminFactory())
        first = min([world["ESS"], world["WES"]], key=lambda c: c.name)

        fresh = api.get(reverse("record_create"))
        session = api.session
        session["last_record_country"] = world["WES"].pk
        session.save()
        remembered = api.get(reverse("record_create"))

        assert fresh.url.endswith(f"?country={first.pk}")
        assert remembered.url.endswith(f"?country={world['WES'].pk}")

    def test_switching_country_keeps_reference_and_date(self, client, world):
        api = login(client, LEPAdminFactory())

        response = api.get(
            reverse("record_create"),
            {
                "country": world["WES"].pk,
                "registration_date": "2026-01-02",
                "beneficiary_reference": "X",
            },
        )

        form = response.context["form"]
        assert form["registration_date"].value() == "2026-01-02"
        assert form["beneficiary_reference"].value() == "X"

    def test_officer_has_no_country_picker(self, client, world):
        response = login(client, world["officer"]).get(reverse("record_create"))

        assert response.context["countries"] == []
        assert 'id="id_country"' not in response.content.decode()

    def test_service_errors_appear_on_the_fields(self, client, world):
        future = (datetime.date.today() + datetime.timedelta(days=5)).isoformat()

        response = login(client, world["officer"]).post(
            reverse("record_create"),
            self.payload(registration_date=future, beneficiary_reference="BAD-1"),
        )

        form = response.context["form"]
        assert "cannot be in the future" in form.errors["registration_date"][0]
        assert "reference format" in form.errors["beneficiary_reference"][0]
        assert not OperationalRecord.objects.filter(beneficiary_reference="BAD-1").exists()

    def test_country_extra_fields_are_typed_inputs(self, client, world):
        CountryConfigurationFactory(
            country=world["ESS"],
            extra_fields=["household_size"],
            required_fields=["household_size"],
        )
        api = login(client, world["officer"])

        missing = api.post(reverse("record_create"), self.payload())
        ok = api.post(reverse("record_create"), self.payload(extra__household_size="4"))

        assert "This field is required." in missing.context["form"].errors["extra__household_size"]
        assert ok.status_code == 302
        assert OperationalRecord.objects.latest("id").extra_data == {"household_size": 4}


class TestRecordDetail:
    def test_other_countrys_record_is_404(self, client, world):
        record = world["WES"].records.first()

        response = login(client, world["officer"]).get(
            reverse("record_detail", args=[record.public_id])
        )

        assert response.status_code == 404

    def test_only_allowed_moves_are_offered_and_applied(self, client, world):
        record = world["ESS"].records.first()  # verified
        url = reverse("record_detail", args=[record.public_id])
        api = login(client, world["officer"])

        assert api.get(url).context["allowed"] == ("enrolled", "rejected")

        api.post(url, {"status": "enrolled"})
        record.refresh_from_db()
        assert record.status == "enrolled"

    def test_disallowed_move_shows_the_reason(self, client, world):
        record = world["ESS"].records.first()  # verified
        url = reverse("record_detail", args=[record.public_id])

        response = login(client, world["officer"]).post(url, {"status": "exited"}, follow=True)

        assert "not allowed in Essos" in page_text(response)
        record.refresh_from_db()
        assert record.status == "verified"


class TestUsers:
    def test_country_admin_sees_own_country_only(self, client, world):
        CountryAdminFactory(country=world["WES"], username="westeros_admin")
        admin = CountryAdminFactory(country=world["ESS"], username="essos_admin")

        page = login(client, admin).get(reverse("user_list")).context["page"]

        assert {"essos_admin", "essos_officer"} <= {u.username for u in page}
        assert {u.country_id for u in page} == {world["ESS"].pk}  # no HQ, no Westeros


class TestLoginPage:
    def test_login_page_renders_without_the_app_shell(self, client):
        content = page_text(client.get(reverse("login")))

        assert "Sign in to your account" in content
        assert 'name="remember"' in content
        assert "appSidebar" not in content  # no sidebar before signing in

    @pytest.mark.parametrize(("remember", "browser_session"), [(None, True), ("1", False)])
    def test_remember_me_controls_session_length(self, client, remember, browser_session):
        UserFactory(username="essos_officer", country=CountryFactory())
        data = {"username": "essos_officer", "password": "pass-for-tests-only"}
        if remember:
            data["remember"] = remember

        response = client.post(reverse("login"), data)

        assert response.status_code == 302
        assert client.session.get_expire_at_browser_close() is browser_session

    def test_wrong_password_shows_a_generic_error(self, client):
        response = client.post(reverse("login"), {"username": "nobody", "password": "x"})

        assert "Username or password was not accepted." in page_text(response)


class TestAppShell:
    def test_sidebar_lists_the_countries_the_user_may_see(self, client, world):
        officer_page = page_text(login(client, world["officer"]).get(reverse("dashboard")))
        hq_page = page_text(login(client, LEPAdminFactory()).get(reverse("dashboard")))

        assert "Your country" in officer_page and ">Westeros<" not in officer_page
        assert ">Westeros<" in hq_page and ">Essos<" in hq_page

    def test_current_page_is_highlighted(self, client, world):
        content = page_text(login(client, world["officer"]).get(reverse("record_list")))

        assert 'aria-current="page"' in content
        assert f'href="{reverse("record_list")}" aria-current="page"' in content

    def test_top_bar_search_goes_to_records(self, client, world):
        content = page_text(login(client, world["officer"]).get(reverse("dashboard")))

        assert f'action="{reverse("record_list")}"' in content


class TestListTables:
    def test_lep_staff_can_add_and_edit_users_through_the_admin(self, client, world):
        hq = LEPAdminFactory(is_staff=True)

        content = page_text(login(client, hq).get(reverse("user_list")))

        assert reverse("admin:accounts_user_add") in content
        assert reverse("admin:accounts_user_change", args=[world["officer"].pk]) in content

    def test_country_admin_sees_a_read_only_users_table(self, client, world):
        admin = CountryAdminFactory(country=world["ESS"])

        content = page_text(login(client, admin).get(reverse("user_list")))

        assert reverse("admin:accounts_user_add") not in content
        assert "/change/" not in content
        assert "Read-only" in content

    def test_record_rows_link_to_their_detail_page(self, client, world):
        record = world["ESS"].records.first()

        content = page_text(login(client, world["officer"]).get(reverse("record_list")))

        assert reverse("record_detail", args=[record.public_id]) in content
        assert f'<span class="visually-hidden">, {record.beneficiary_reference}</span>' in content


class TestDashboardCharts:
    def test_chart_data_is_embedded_safely_for_the_scripts(self, client, world):
        response = login(client, LEPAdminFactory()).get(reverse("dashboard"))

        data = response.context["chart_data"]
        assert len(data["months"]) == 12 and data["months"][-1][:3].isalpha()
        assert [s["name"] for s in data["trend"]] == ["Essos", "Westeros"]
        assert data["active"] == {"active": 5, "total": 5}
        content = page_text(response)
        assert 'id="dashboard-data" type="application/json"' in content
        assert "apexcharts@3.54.1" in content and "js/dashboard.js" in content

    def test_country_dashboard_charts_and_latest_table_are_scoped(self, client, world):
        response = login(client, world["officer"]).get(reverse("dashboard"))

        assert [s["name"] for s in response.context["chart_data"]["trend"]] == ["Essos"]
        assert {r.country.code for r in response.context["latest"]} == {"ESS"}

    def test_pages_without_charts_do_not_load_the_chart_library(self, client, world):
        content = page_text(login(client, world["officer"]).get(reverse("record_list")))

        assert "apexcharts" not in content


@pytest.mark.parametrize(
    ("current", "previous", "expected"), [(30, 20, 50), (10, 20, -50), (5, 0, None), (0, 0, None)]
)
def test_percent_change(current, previous, expected):
    from core.views import _percent_change

    assert _percent_change(current, previous) == expected


def test_month_labels_and_cumulative_helpers():
    from core.views import _cumulative, _month_labels

    assert _month_labels(["2026-01", "2026-12"]) == ["Jan 26", "Dec 26"]
    assert _cumulative([1, 2, 3]) == [1, 3, 6]


class TestCountrySwitcher:
    def test_lep_admin_can_switch_from_all_countries_to_one(self, client, world):
        content = page_text(login(client, LEPAdminFactory()).get(reverse("dashboard")))

        assert "Showing: </span>All countries" in content
        assert reverse("country_dashboard", args=[world["WES"].pk]) in content
        assert reverse("country_dashboard", args=[world["ESS"].pk]) in content

    def test_selected_country_is_marked_and_all_countries_is_offered(self, client, world):
        url = reverse("country_dashboard", args=[world["ESS"].pk])

        content = page_text(login(client, LEPAdminFactory()).get(url))

        assert "Showing: </span>Essos" in content
        assert f'href="{url}" aria-current="page"' in content
        assert f'href="{reverse("dashboard")}"' in content

    def test_country_users_do_not_get_a_switcher(self, client, world):
        content = page_text(login(client, world["officer"]).get(reverse("dashboard")))

        assert "Showing: </span>" not in content


class TestRecordFiltersUi:
    def test_active_filters_show_as_removable_chips(self, client, world):
        response = login(client, LEPAdminFactory()).get(
            reverse("record_list"), {"country": "ESS", "status": "verified"}
        )

        chips = {c["label"]: c for c in response.context["active_filters"]}
        assert chips["Country"]["value"] == "Essos"
        assert chips["Status"]["value"] == "Verified"
        assert chips["Country"]["remove"] == "status=verified"  # removes only itself
        assert "Clear all" in page_text(response)

    def test_program_and_district_options_follow_the_selected_country(self, client, world):
        response = login(client, LEPAdminFactory()).get(reverse("record_list"), {"country": "WES"})

        district_codes = {d["code"] for d in response.context["districts"]}
        assert district_codes == set(world["WES"].districts.values_list("code", flat=True))
        assert "MEE" not in district_codes

    def test_sorting_by_reference(self, client, world):
        page = (
            login(client, world["officer"])
            .get(reverse("record_list"), {"ordering": "beneficiary_reference"})
            .context["page"]
        )

        refs = [r.beneficiary_reference for r in page]
        assert refs == sorted(refs)

    def test_no_chips_or_clear_button_without_filters(self, client, world):
        response = login(client, world["officer"]).get(reverse("record_list"))

        assert response.context["active_filters"] == []
        assert "Clear all" not in page_text(response)


class TestRecordDetailUi:
    def test_workflow_steps_mark_current_and_next(self, client, world):
        record = world["ESS"].records.first()  # verified

        response = login(client, world["officer"]).get(
            reverse("record_detail", args=[record.public_id])
        )

        states = {s["status"]: s["state"] for s in response.context["steps"]}
        assert states["verified"] == "current"
        assert states["enrolled"] == "next" and states["rejected"] == "next"
        assert states["registered"] == "other"
        content = page_text(response)
        assert "Move to enrolled" in content and ">Reject</button>" in content.replace("\n", "")

    def test_final_status_offers_no_actions(self, client, world):
        record = OperationalRecordFactory(country=world["ESS"], status="exited")

        content = page_text(
            login(client, world["officer"]).get(reverse("record_detail", args=[record.public_id]))
        )

        assert "This is a final status" in content
        assert 'name="status"' not in content
