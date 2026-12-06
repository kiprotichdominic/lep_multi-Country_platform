"""Web UI: same scoping, services and rules as the API, rendered as pages."""

import datetime

import pytest
from django.urls import reverse

from accounts.models import User
from accounts.tests.factories import CountryAdminFactory, LEPAdminFactory, UserFactory
from countries.models import Country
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

    def test_switching_country_keeps_date(self, client, world):
        api = login(client, LEPAdminFactory())

        response = api.get(
            reverse("record_create"),
            {
                "country": world["WES"].pk,
                "registration_date": "2026-01-02",
            },
        )

        form = response.context["form"]
        assert form["registration_date"].value() == "2026-01-02"
        assert "beneficiary_reference" not in form.fields

    def test_officer_has_no_country_picker(self, client, world):
        response = login(client, world["officer"]).get(reverse("record_create"))

        assert response.context["countries"] == []
        assert 'id="id_country"' not in response.content.decode()

    def test_service_errors_appear_on_the_fields(self, client, world):
        future = (datetime.date.today() + datetime.timedelta(days=5)).isoformat()
        before = OperationalRecord.objects.count()

        response = login(client, world["officer"]).post(
            reverse("record_create"), self.payload(registration_date=future)
        )

        form = response.context["form"]
        assert "cannot be in the future" in form.errors["registration_date"][0]
        assert OperationalRecord.objects.count() == before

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

    def test_user_list_links_each_account_to_its_detail_page(self, client, world):
        admin = CountryAdminFactory(country=world["ESS"])

        content = page_text(login(client, admin).get(reverse("user_list")))

        assert reverse("user_detail", args=[world["officer"].pk]) in content
        assert f'aria-label="View {world["officer"].username}"' in content

    def test_user_detail_shows_the_account_and_its_record_count(self, client, world):
        officer = world["officer"]
        OperationalRecordFactory.create_batch(2, country=world["ESS"], created_by=officer)
        admin = CountryAdminFactory(country=world["ESS"])

        response = login(client, admin).get(reverse("user_detail", args=[officer.pk]))

        assert response.status_code == 200
        assert response.context["account"] == officer
        assert response.context["record_count"] == 2
        assert len(response.context["recent"]) == 2
        assert sum(count for _, count in response.context["by_status"]) == 2
        assert "/change/" not in page_text(response)  # country admins cannot edit accounts

    def test_country_admin_cannot_open_another_countrys_user(self, client, world):
        other = UserFactory(country=world["WES"], username="westeros_officer")
        admin = CountryAdminFactory(country=world["ESS"])

        response = login(client, admin).get(reverse("user_detail", args=[other.pk]))

        assert response.status_code == 404

    def test_officers_cannot_open_user_details(self, client, world):
        response = login(client, world["officer"]).get(
            reverse("user_detail", args=[world["officer"].pk])
        )

        assert response.status_code == 403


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
    def test_sidebar_has_no_country_list(self, client, world):
        # Dashboard already opens a country user's own country; LEP Admins pick a
        # country from the dashboard switcher, so the sidebar doesn't repeat them.
        officer_page = page_text(login(client, world["officer"]).get(reverse("dashboard")))
        hq_page = page_text(login(client, LEPAdminFactory()).get(reverse("dashboard")))

        assert "Your country" not in officer_page
        assert "app-nav-heading" not in hq_page
        assert reverse("country_dashboard", args=[world["ESS"].pk]) in hq_page

    def test_api_docs_link_is_for_lep_admins_only(self, client, world):
        docs = reverse("api:v1:docs")
        officer_page = page_text(login(client, world["officer"]).get(reverse("dashboard")))
        hq_page = page_text(login(client, LEPAdminFactory()).get(reverse("dashboard")))

        assert docs not in officer_page
        assert docs in hq_page

    def test_current_page_is_highlighted(self, client, world):
        content = page_text(login(client, world["officer"]).get(reverse("record_list")))

        assert 'aria-current="page"' in content
        assert f'href="{reverse("record_list")}" aria-current="page"' in content

    def test_top_bar_search_goes_to_records(self, client, world):
        content = page_text(login(client, world["officer"]).get(reverse("dashboard")))

        assert f'action="{reverse("record_list")}"' in content


class TestListTables:
    def test_users_are_added_and_edited_in_the_app(self, client, world):
        content = page_text(login(client, LEPAdminFactory()).get(reverse("user_list")))

        assert reverse("user_create") in content
        assert reverse("user_edit", args=[world["officer"].pk]) in content
        assert "/admin/" not in content.split("<main", 1)[-1]  # no admin-console links

    def test_country_admin_gets_no_edit_link_for_staff_accounts(self, client, world):
        admin = CountryAdminFactory(country=world["ESS"])
        staff = UserFactory(country=world["ESS"], is_staff=True)

        content = page_text(login(client, admin).get(reverse("user_list")))

        assert reverse("user_edit", args=[world["officer"].pk]) in content
        assert reverse("user_edit", args=[staff.pk]) not in content

    def test_record_rows_link_to_their_detail_page(self, client, world):
        record = world["ESS"].records.first()

        content = page_text(login(client, world["officer"]).get(reverse("record_list")))

        assert reverse("record_detail", args=[record.public_id]) in content
        assert f'aria-label="View {record.beneficiary_reference}"' in content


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


class TestPageHeader:
    def test_record_detail_has_breadcrumbs_and_back_link(self, client, world):
        record = world["ESS"].records.first()

        response = login(client, world["officer"]).get(
            reverse("record_detail", args=[record.public_id])
        )

        country_url = f"{reverse('record_list')}?country=ESS"
        assert response.context["breadcrumbs"] == [
            ("Records", reverse("record_list")),
            ("Essos", country_url),
            (record.beneficiary_reference, None),
        ]
        assert response.context["back_url"] == country_url
        assert 'aria-label="Breadcrumb"' in page_text(response)

    def test_top_level_pages_have_no_breadcrumbs(self, client, world):
        response = login(client, world["officer"]).get(reverse("record_list"))

        assert "breadcrumbs" not in response.context
        assert 'aria-label="Breadcrumb"' not in page_text(response)

    def test_country_dashboard_links_back_to_consolidated_for_admins(self, client, world):
        response = login(client, LEPAdminFactory()).get(
            reverse("country_dashboard", args=[world["ESS"].pk])
        )

        assert response.context["back_url"] == reverse("dashboard")


class TestPlaceholders:
    def test_extra_fields_have_placeholders(self, client, world):
        CountryConfigurationFactory(
            country=world["ESS"], extra_fields=["household_size", "village"]
        )

        form = login(client, world["officer"]).get(reverse("record_create")).context["form"]

        assert "beneficiary_reference" not in form.fields
        assert form.fields["extra__household_size"].widget.attrs["placeholder"] == "1–50"
        assert form.fields["extra__village"].widget.attrs["placeholder"] == "Enter village"


def rows(prefix, new=(), existing=()):
    """POST data for a district/program formset.

    ``existing``: dicts with ``id`` (and name/is_active/DELETE) for saved rows;
    ``new``: (code, name) pairs, or dicts for extra fields.
    """
    data = {
        f"{prefix}-TOTAL_FORMS": str(len(existing) + len(new)),
        f"{prefix}-INITIAL_FORMS": str(len(existing)),
    }
    entries = list(existing) + [
        item if isinstance(item, dict) else {"code": item[0], "name": item[1]} for item in new
    ]
    for index, entry in enumerate(entries):
        if prefix == "programs":
            entry = {"is_active": "on", **entry}
        for key, value in entry.items():
            if value is False:
                continue
            data[f"{prefix}-{index}-{key}"] = value
    return data


def existing_rows(country, prefix, **changes):
    """Unchanged formset rows for every saved district/program; ``changes`` by code."""
    items = getattr(country, prefix).order_by("name")
    out = []
    for item in items:
        row = {"id": str(item.pk), "name": item.name}
        if prefix == "programs":
            row["is_active"] = "on" if item.is_active else False
        row.update(changes.get(item.code, {}))
        out.append(row)
    return out


class TestCountries:
    def payload(
        self,
        districts=(("SUN", "Sunspear"), ("WAT", "Water Gardens")),
        programs=(("CASH", "Cash Transfers"),),
        **overrides,
    ):
        data = {
            "name": "Dorne",
            "code": "dor",
            "timezone": "Africa/Nairobi",
            "currency": "usd",
            "workflow": "with_review",
            "reference_prefix": "",
            "reference_digits": "5",
            "extra_fields": ["household_size", "village"],
            "required_fields": ["village"],
            **rows("districts", districts),
            **rows("programs", programs),
        }
        data.update(overrides)
        return data

    @pytest.mark.parametrize("name", ["country_list", "country_create"])
    def test_only_lep_admins_manage_countries(self, client, world, name):
        country_admin = CountryAdminFactory(country=world["ESS"])

        assert login(client, world["officer"]).get(reverse(name)).status_code == 403
        assert login(client, country_admin).get(reverse(name)).status_code == 403
        assert login(client, LEPAdminFactory()).get(reverse(name)).status_code == 200

    def test_country_admin_cannot_post_a_country(self, client, world):
        admin = CountryAdminFactory(country=world["ESS"])

        response = login(client, admin).post(reverse("country_create"), self.payload())

        assert response.status_code == 403
        assert not Country.objects.filter(code="DOR").exists()

    def test_list_shows_every_country_and_links_to_its_detail_page(self, client, world):
        response = login(client, LEPAdminFactory()).get(reverse("country_list"))

        rows_ = {row["country"].code: row["country"] for row in response.context["rows"]}
        assert set(rows_) == {"WES", "ESS"}
        assert rows_["WES"].record_count == 3
        assert rows_["ESS"].district_count == world["ESS"].districts.count()
        assert reverse("country_detail", args=[world["ESS"].pk]) in page_text(response)

    def test_add_page_starts_with_one_blank_row_each(self, client, world):
        response = login(client, LEPAdminFactory()).get(reverse("country_create"))

        assert len(response.context["districts"].forms) == 1
        assert len(response.context["programs"].forms) == 1

    def test_add_page_previews_the_reference_format(self, client, world):
        response = login(client, LEPAdminFactory()).get(reverse("country_create"))
        html = response.content.decode()

        assert 'id="reference-preview"' in html
        assert 'min="4"' in html and 'max="12"' in html

    def test_lep_admin_adds_a_country_with_rules_and_reference_data(self, client, world):
        response = login(client, LEPAdminFactory()).post(reverse("country_create"), self.payload())

        country = Country.objects.get(code="DOR")
        assert response.status_code == 302
        assert response["Location"] == reverse("country_dashboard", args=[country.pk])
        assert country.currency == "USD" and country.timezone == "Africa/Nairobi"
        config = country.configuration
        assert config.workflow == "with_review"
        assert config.extra_fields == ["household_size", "village"]
        assert config.required_fields == ["village"]
        assert country.reference_example() == "DOR-00001"
        assert sorted(country.districts.values_list("code", flat=True)) == ["SUN", "WAT"]
        assert list(country.programs.values_list("code", "is_active")) == [("CASH", True)]

    def test_new_country_is_ready_for_records(self, client, world):
        admin = login(client, LEPAdminFactory())
        admin.post(reverse("country_create"), self.payload())
        country = Country.objects.get(code="DOR")

        response = admin.post(
            f"{reverse('record_create')}?country={country.pk}",
            {
                "district": "SUN",
                "program": "CASH",
                "registration_date": "2026-01-01",
                "extra__village": "Sunspear",
            },
        )

        record = OperationalRecord.objects.get(country=country)
        assert response.status_code == 302
        assert record.beneficiary_reference == "DOR-00001"

    def test_blank_and_removed_rows_are_skipped(self, client, world):
        login(client, LEPAdminFactory()).post(
            reverse("country_create"),
            self.payload(
                districts=(
                    ("SUN", "Sunspear"),
                    ("", ""),
                    {"code": "X", "name": "", "DELETE": "on"},
                ),
            ),
        )

        country = Country.objects.get(code="DOR")
        assert list(country.districts.values_list("code", flat=True)) == ["SUN"]

    @pytest.mark.parametrize(
        "overrides, form, field",
        [
            ({"code": "WES"}, "country_form", "code"),
            ({"name": "Essos"}, "country_form", "name"),
            ({"code": "DO"}, "country_form", "code"),
            ({"currency": "dollars"}, "country_form", "currency"),
            ({"required_fields": ["national_id"]}, "rules_form", "required_fields"),
            ({"reference_digits": "2"}, "rules_form", "reference_digits"),
        ],
    )
    def test_invalid_details_save_nothing(self, client, world, overrides, form, field):
        response = login(client, LEPAdminFactory()).post(
            reverse("country_create"), self.payload(**overrides)
        )

        assert response.status_code == 200
        assert field in response.context[form].errors
        assert Country.objects.count() == 2

    @pytest.mark.parametrize(
        "districts, field",
        [
            ((("S", "Sunspear"),), "code"),
            ((("SUN", ""),), "name"),
            ((("SUN", "Sunspear"), ("sun", "Other")), "code"),
            ((("SUN", "Sunspear"), ("OTH", "sunspear")), "name"),
        ],
    )
    def test_invalid_rows_save_nothing(self, client, world, districts, field):
        response = login(client, LEPAdminFactory()).post(
            reverse("country_create"), self.payload(districts=districts)
        )

        assert response.status_code == 200
        assert any(field in errors for errors in response.context["districts"].errors)
        assert Country.objects.count() == 2

    def test_districts_and_programs_are_optional(self, client, world):
        response = login(client, LEPAdminFactory()).post(
            reverse("country_create"), self.payload(districts=(), programs=()), follow=True
        )

        assert Country.objects.filter(code="DOR").exists()
        assert "Add its districts and programs" in page_text(response)

    def test_sidebar_links_countries_for_lep_admins_only(self, client, world):
        admin_nav = page_text(login(client, LEPAdminFactory()).get(reverse("dashboard")))
        officer_nav = page_text(login(client, world["officer"]).get(reverse("dashboard")))

        link = f'href="{reverse("country_list")}"'
        assert link in admin_nav
        assert link not in officer_nav


class TestCountryDetail:
    def test_shows_settings_rules_and_reference_data(self, client, world):
        ess = world["ESS"]
        CountryConfigurationFactory(country=ess, workflow="with_review", extra_fields=["village"])

        response = login(client, LEPAdminFactory()).get(reverse("country_detail", args=[ess.pk]))
        text = page_text(response)

        assert response.status_code == 200
        assert response.context["workflow"].key == "with_review"
        assert "Village" in text and "MEE district" in text and "Cash Transfers" in text
        assert response.context["country"].record_count == 2
        assert reverse("country_edit", args=[ess.pk]) in text
        assert response.context["back_url"] == reverse("country_list")

    def test_configuration_tab_shows_every_setting(self, client, world):
        ess = world["ESS"]
        CountryConfigurationFactory(
            country=ess,
            reference_prefix="ESX",
            reference_digits=4,
            extra_fields=["village"],
            required_fields=["village"],
        )

        response = login(client, LEPAdminFactory()).get(reverse("country_detail", args=[ess.pk]))
        text = page_text(response)

        assert 'id="pane-configuration"' in text and "Edit configuration" in text
        assert response.context["reference_prefix"] == "ESX"
        assert response.context["reference_digits"] == 4
        assert response.context["required_fields"] == ["Village"]
        assert "ESX-0001" in text

    def test_country_without_configuration_shows_the_defaults(self, client, world):
        ess = world["ESS"]

        response = login(client, LEPAdminFactory()).get(reverse("country_detail", args=[ess.pk]))

        assert response.context["config"] is None
        assert response.context["reference_prefix"] == "ESS"
        assert "Set up configuration" in page_text(response)

    def test_country_users_cannot_open_it(self, client, world):
        url = reverse("country_detail", args=[world["ESS"].pk])

        assert login(client, world["officer"]).get(url).status_code == 403


class TestAddReferenceDataFromDetail:
    def url(self, country, kind):
        return reverse("country_reference_add", args=[country.pk, kind])

    def test_detail_page_offers_add_forms(self, client, world):
        ess = world["ESS"]
        text = page_text(
            login(client, LEPAdminFactory()).get(reverse("country_detail", args=[ess.pk]))
        )

        assert self.url(ess, "districts") in text and self.url(ess, "programs") in text

    def test_lep_admin_adds_a_district(self, client, world):
        ess = world["ESS"]

        response = login(client, LEPAdminFactory()).post(
            self.url(ess, "districts"), {"district-name": " Pentos ", "district-code": "pen"}
        )

        assert response.status_code == 302
        assert response["Location"] == reverse("country_detail", args=[ess.pk]) + "#districts"
        assert ess.districts.filter(code="PEN", name="Pentos").exists()

    def test_lep_admin_adds_an_active_program(self, client, world):
        ess = world["ESS"]

        login(client, LEPAdminFactory()).post(
            self.url(ess, "programs"), {"program-name": "School Meals", "program-code": "MEALS"}
        )

        assert ess.programs.get(code="MEALS").is_active

    def test_codes_and_names_clash_only_within_the_country(self, client, world):
        ess = world["ESS"]
        before = ess.programs.count()

        response = login(client, LEPAdminFactory()).post(
            self.url(ess, "programs"), {"program-name": "cash transfers", "program-code": "CASH"}
        )

        form = response.context["program_form"]
        assert response.status_code == 200
        assert response.context["open_form"] == "programs"
        assert "code" in form.errors and "name" in form.errors
        assert ess.programs.count() == before
        # The same code is fine in another country.
        DistrictFactory(country=world["WES"], code="PEN", name="Pentos")
        login(client, LEPAdminFactory()).post(
            self.url(ess, "districts"), {"district-name": "Pentos", "district-code": "PEN"}
        )
        assert ess.districts.filter(code="PEN").exists()

    def test_invalid_code_is_refused(self, client, world):
        ess = world["ESS"]

        response = login(client, LEPAdminFactory()).post(
            self.url(ess, "districts"), {"district-name": "Bad", "district-code": "no spaces!"}
        )

        assert "code" in response.context["district_form"].errors
        assert not ess.districts.filter(name="Bad").exists()

    def test_unknown_kind_is_404(self, client, world):
        response = login(client, LEPAdminFactory()).post(self.url(world["ESS"], "villages"), {})

        assert response.status_code == 404

    def test_only_lep_admins_add(self, client, world):
        ess = world["ESS"]
        data = {"district-name": "Pentos", "district-code": "PEN"}

        url = self.url(ess, "districts")
        assert login(client, world["officer"]).post(url, data).status_code == 403
        admin = CountryAdminFactory(country=ess)
        assert login(client, admin).post(self.url(ess, "districts"), data).status_code == 403
        assert login(client, LEPAdminFactory()).get(self.url(ess, "districts")).status_code == 405
        assert not ess.districts.filter(code="PEN").exists()


class TestEditCountry:
    def edit_payload(
        self, country, districts=None, programs=None, new_districts=(), new_programs=(), **overrides
    ):
        data = {
            "name": country.name,
            "timezone": country.timezone,
            "currency": country.currency,
            "workflow": "standard",
            "reference_prefix": "",
            "reference_digits": "6",
            **rows("districts", new_districts, districts or existing_rows(country, "districts")),
            **rows("programs", new_programs, programs or existing_rows(country, "programs")),
        }
        data.update(overrides)
        return data

    @pytest.mark.parametrize("name", ["country_edit", "country_set_active"])
    def test_only_lep_admins_edit_countries(self, client, world, name):
        url = reverse(name, args=[world["ESS"].pk])
        country_admin = CountryAdminFactory(country=world["ESS"])

        assert login(client, world["officer"]).post(url, {"active": "0"}).status_code == 403
        assert login(client, country_admin).post(url, {"active": "0"}).status_code == 403
        world["ESS"].refresh_from_db()
        assert world["ESS"].is_active

    def test_edit_form_starts_from_current_values(self, client, world):
        ess = world["ESS"]
        CountryConfigurationFactory(country=ess, workflow="with_review", extra_fields=["village"])

        context = (
            login(client, LEPAdminFactory()).get(reverse("country_edit", args=[ess.pk])).context
        )

        assert context["rules_form"]["workflow"].value() == "with_review"
        assert context["rules_form"]["extra_fields"].value() == ["village"]
        assert context["country_form"].fields["code"].disabled
        assert len(context["districts"].forms) == ess.districts.count()
        assert all(form.fields["code"].disabled for form in context["districts"].forms)

    def test_lep_admin_edits_details_and_rules(self, client, world):
        ess = world["ESS"]
        CountryConfigurationFactory(country=ess)

        response = login(client, LEPAdminFactory()).post(
            reverse("country_edit", args=[ess.pk]),
            self.edit_payload(
                ess,
                name="Essos East",
                code="ZZZ",  # ignored: the code is fixed
                currency="eur",
                extra_fields=["village"],
            ),
        )

        ess.refresh_from_db()
        assert response.status_code == 302
        assert response["Location"] == reverse("country_detail", args=[ess.pk])
        assert (ess.name, ess.code, ess.currency) == ("Essos East", "ESS", "EUR")
        assert ess.configuration.extra_fields == ["village"]
        assert ess.configuration.version == 2

    def test_rename_add_and_switch_off_reference_data(self, client, world):
        ess = world["ESS"]

        login(client, LEPAdminFactory()).post(
            reverse("country_edit", args=[ess.pk]),
            self.edit_payload(
                ess,
                districts=existing_rows(ess, "districts", MEE={"name": "Meereen", "code": "XXX"}),
                programs=existing_rows(ess, "programs", CASH={"is_active": False}),
                new_districts=[("PEN", "Pentos")],
                new_programs=[("FOOD", "Food Aid")],
            ),
        )

        assert ess.districts.get(code="MEE").name == "Meereen"  # code stays
        assert ess.districts.filter(code="PEN").exists()
        assert not ess.programs.get(code="CASH").is_active
        assert ess.programs.get(code="FOOD").is_active

    def test_unused_rows_can_be_removed(self, client, world):
        ess = world["ESS"]
        spare = DistrictFactory(country=ess, code="SPA", name="Spare")

        login(client, LEPAdminFactory()).post(
            reverse("country_edit", args=[ess.pk]),
            self.edit_payload(ess, districts=existing_rows(ess, "districts", SPA={"DELETE": "on"})),
        )

        assert not ess.districts.filter(pk=spare.pk).exists()

    def test_rows_used_by_records_cannot_be_removed(self, client, world):
        ess = world["ESS"]
        used = OperationalRecord.objects.filter(country=ess).first().district

        response = login(client, LEPAdminFactory()).post(
            reverse("country_edit", args=[ess.pk]),
            self.edit_payload(
                ess, districts=existing_rows(ess, "districts", **{used.code: {"DELETE": "on"}})
            ),
        )

        assert response.status_code == 200
        assert "cannot be removed" in response.context["districts"].non_form_errors()[0]
        assert ess.districts.filter(pk=used.pk).exists()

    def test_new_rows_cannot_reuse_existing_codes_or_names(self, client, world):
        ess = world["ESS"]

        response = login(client, LEPAdminFactory()).post(
            reverse("country_edit", args=[ess.pk]),
            self.edit_payload(ess, new_districts=[("MEE", "Another"), ("NEW", "mee district")]),
        )

        errors = response.context["districts"].errors
        assert response.status_code == 200
        assert any("code" in e for e in errors) and any("name" in e for e in errors)
        assert ess.districts.filter(code="MEE").count() == 1

    def test_creates_rules_for_a_country_without_any(self, client, world):
        ess = world["ESS"]

        login(client, LEPAdminFactory()).post(
            reverse("country_edit", args=[ess.pk]),
            self.edit_payload(ess, workflow="with_review"),
        )

        ess.refresh_from_db()
        assert ess.configuration.workflow == "with_review"

    def test_workflow_that_would_strand_records_is_refused(self, client, world):
        ess = world["ESS"]
        CountryConfigurationFactory(country=ess, workflow="with_review")
        OperationalRecordFactory(country=ess, status="pending_review")

        response = login(client, LEPAdminFactory()).post(
            reverse("country_edit", args=[ess.pk]), self.edit_payload(ess, workflow="standard")
        )

        assert response.status_code == 200
        assert "pending review" in response.context["rules_form"].errors["workflow"][0]
        ess.configuration.refresh_from_db()
        assert ess.configuration.workflow == "with_review"

    def test_failed_save_keeps_the_saved_name_in_the_header(self, client, world):
        ess = world["ESS"]

        response = login(client, LEPAdminFactory()).post(
            reverse("country_edit", args=[ess.pk]),
            self.edit_payload(ess, name="Renamed", currency="nope"),
        )

        assert response.context["title"] == "Edit Essos"
        ess.refresh_from_db()
        assert ess.name == "Essos"

    def test_deactivate_and_reactivate(self, client, world):
        ess, admin = world["ESS"], login(client, LEPAdminFactory())
        url = reverse("country_set_active", args=[ess.pk])

        response = admin.post(url, {"active": "0"})
        ess.refresh_from_db()
        assert response["Location"] == reverse("country_detail", args=[ess.pk])
        assert not ess.is_active
        page = admin.get(reverse("record_create"), follow=True)
        assert ess not in page.context["nav_countries"]
        assert ess not in page.context["countries"]

        admin.post(url, {"active": "1"})
        ess.refresh_from_db()
        assert ess.is_active

    def test_deactivated_country_refuses_new_records(self, client, world):
        ess = world["ESS"]
        login(client, LEPAdminFactory()).post(
            reverse("country_set_active", args=[ess.pk]), {"active": "0"}
        )

        response = login(client, world["officer"]).post(
            reverse("record_create"),
            {"district": "MEE", "program": "CASH", "registration_date": "2026-01-01"},
        )

        assert response.status_code == 200
        assert OperationalRecord.objects.filter(country=ess).count() == 2

    def test_set_active_needs_post(self, client, world):
        response = login(client, LEPAdminFactory()).get(
            reverse("country_set_active", args=[world["ESS"].pk])
        )

        assert response.status_code == 405


class TestConfirmations:
    """Dangerous actions carry a data-confirm message for the shared confirmation dialog."""

    def test_deactivating_a_country_asks_first(self, client, world):
        text = page_text(
            login(client, LEPAdminFactory()).get(reverse("country_detail", args=[world["ESS"].pk]))
        )

        assert 'data-confirm-title="Deactivate Essos?"' in text
        assert 'id="confirmModal"' in text

    def test_every_workflow_action_asks_first(self, client, world):
        record = OperationalRecord.objects.filter(country=world["WES"]).first()

        text = page_text(
            login(client, LEPAdminFactory()).get(reverse("record_detail", args=[record.public_id]))
        )

        ref = record.beneficiary_reference
        assert f'data-confirm-title="Reject {ref}?"' in text
        assert f'data-confirm-title="Move {ref} to verified?"' in text
        # An ordinary move is not styled as destructive; Reject is.
        assert 'data-confirm-tone="primary"' in text
        assert text.count('name="status"') == text.count("data-confirm-title=")

    def test_edit_form_knows_the_saved_workflow_when_records_exist(self, client, world):
        text = page_text(
            login(client, LEPAdminFactory()).get(reverse("country_edit", args=[world["ESS"].pk]))
        )

        assert 'data-workflow="standard"' in text


def test_timezone_choices_group_by_region_and_keep_a_saved_legacy_alias():
    from core.forms import _timezone_choices

    choices = dict(_timezone_choices("US/Pacific"))
    assert ("Africa/Nairobi", "Nairobi") in choices["Africa"]
    assert ("America/Argentina/Buenos_Aires", "Argentina / Buenos Aires") in choices["America"]
    assert choices["Other"] == [("US/Pacific", "US/Pacific")]
    assert "Other" not in dict(_timezone_choices("Africa/Nairobi"))


# --- Managing users ---------------------------------------------------------------------

NEW_PASSWORD = "Tangerine-Harbour-42"


def account_data(**overrides):
    data = {
        "first_name": "Arya",
        "last_name": "Stark",
        "username": "arya",
        "email": "arya@example.org",
        "role": "COUNTRY_OFFICER",
        "password1": NEW_PASSWORD,
        "password2": NEW_PASSWORD,
    }
    data.update(overrides)
    return data


def edit_data(account, **overrides):
    data = {
        "first_name": account.first_name,
        "last_name": account.last_name,
        "username": account.username,
        "email": account.email,
        "role": account.role,
        "country": account.country_id or "",
        "password1": "",
        "password2": "",
    }
    data.update(overrides)
    return data


class TestManageUsers:
    @pytest.mark.parametrize("name", ["user_create", "user_edit", "user_set_active"])
    def test_officers_cannot_manage_users(self, client, world, name):
        args = [] if name == "user_create" else [world["officer"].pk]

        response = login(client, world["officer"]).post(reverse(name, args=args), account_data())

        assert response.status_code == 403

    def test_lep_admin_adds_a_country_user(self, client, world):
        data = account_data(country=world["WES"].pk)

        response = login(client, LEPAdminFactory()).post(reverse("user_create"), data)

        account = User.objects.get(username="arya")
        assert response.status_code == 302
        assert response["Location"] == reverse("user_detail", args=[account.pk])
        assert (account.role, account.country, account.get_full_name()) == (
            "COUNTRY_OFFICER",
            world["WES"],
            "Arya Stark",
        )
        assert account.check_password(NEW_PASSWORD)
        assert not (account.is_staff or account.is_superuser)

    def test_lep_admin_adds_an_lep_admin_without_a_country(self, client, world):
        # A country picked before switching the role to LEP Admin is dropped.
        data = account_data(role="LEP_ADMIN", country=world["WES"].pk)

        login(client, LEPAdminFactory()).post(reverse("user_create"), data)

        assert User.objects.get(username="arya").country is None

    def test_country_role_needs_a_country(self, client, world):
        response = login(client, LEPAdminFactory()).post(reverse("user_create"), account_data())

        assert response.status_code == 200
        assert "country" in response.context["form"].errors
        assert not User.objects.filter(username="arya").exists()

    def test_country_admin_adds_users_to_their_own_country_only(self, client, world):
        admin = CountryAdminFactory(country=world["ESS"])
        # Any country sent in the body is ignored.
        data = account_data(country=world["WES"].pk)

        login(client, admin).post(reverse("user_create"), data)

        assert User.objects.get(username="arya").country == world["ESS"]

    def test_country_admin_cannot_create_an_lep_admin(self, client, world):
        admin = CountryAdminFactory(country=world["ESS"])

        response = login(client, admin).post(reverse("user_create"), account_data(role="LEP_ADMIN"))

        assert "role" in response.context["form"].errors
        assert not User.objects.filter(username="arya").exists()
        assert 'value="LEP_ADMIN"' not in page_text(response)  # not even offered

    @pytest.mark.parametrize(
        ("overrides", "field"),
        [
            ({"password2": "Something-Else-99"}, "password2"),
            ({"password1": "password", "password2": "password"}, "password1"),
            ({"password1": "", "password2": ""}, "password1"),
            ({"username": "ESSOS_OFFICER"}, "username"),  # taken, whatever the case
        ],
    )
    def test_invalid_details_are_shown_on_the_fields(self, client, world, overrides, field):
        data = account_data(country=world["ESS"].pk, **overrides)

        response = login(client, LEPAdminFactory()).post(reverse("user_create"), data)

        assert field in response.context["form"].errors
        assert not User.objects.filter(email="arya@example.org").exists()

    def test_edit_form_starts_from_current_values(self, client, world):
        officer = world["officer"]

        response = login(client, LEPAdminFactory()).get(reverse("user_edit", args=[officer.pk]))

        form = response.context["form"]
        assert form["username"].value() == officer.username
        assert form["country"].value() == officer.country_id
        assert not form.fields["password1"].required

    def test_country_admin_edits_a_user_and_keeps_the_password(self, client, world):
        officer = world["officer"]
        admin = CountryAdminFactory(country=world["ESS"])
        data = edit_data(officer, first_name="Daenerys", role="COUNTRY_ADMIN")

        response = login(client, admin).post(reverse("user_edit", args=[officer.pk]), data)

        officer.refresh_from_db()
        assert response.status_code == 302
        assert (officer.first_name, officer.role) == ("Daenerys", "COUNTRY_ADMIN")
        assert officer.country == world["ESS"]
        assert officer.check_password("pass-for-tests-only")

    def test_setting_a_new_password(self, client, world):
        officer = world["officer"]
        data = edit_data(officer, password1=NEW_PASSWORD, password2=NEW_PASSWORD)

        login(client, LEPAdminFactory()).post(reverse("user_edit", args=[officer.pk]), data)

        officer.refresh_from_db()
        assert officer.check_password(NEW_PASSWORD)

    def test_country_admin_cannot_manage_another_countrys_user(self, client, world):
        other = UserFactory(country=world["WES"])
        admin = login(client, CountryAdminFactory(country=world["ESS"]))

        assert admin.get(reverse("user_edit", args=[other.pk])).status_code == 404
        assert admin.post(reverse("user_set_active", args=[other.pk])).status_code == 404

    def test_country_admin_cannot_promote_to_lep_admin(self, client, world):
        officer = world["officer"]
        admin = CountryAdminFactory(country=world["ESS"])

        login(client, admin).post(
            reverse("user_edit", args=[officer.pk]), edit_data(officer, role="LEP_ADMIN")
        )

        officer.refresh_from_db()
        assert officer.role == "COUNTRY_OFFICER"

    @pytest.mark.parametrize(
        ("editor", "target"),
        [
            # Taking over a more powerful account by setting its password.
            ({"role": "COUNTRY_ADMIN"}, {"is_staff": True}),
            ({"role": "LEP_ADMIN", "country": None}, {"is_superuser": True}),
            (
                {"role": "LEP_ADMIN", "country": None},
                {"is_staff": True, "role": "LEP_ADMIN", "country": None},
            ),
        ],
    )
    def test_nobody_edits_a_more_powerful_account(self, client, world, editor, target):
        editor = UserFactory(**{"country": world["ESS"], **editor})
        target = UserFactory(**{"country": world["ESS"], **target})

        response = login(client, editor).get(reverse("user_edit", args=[target.pk]))

        assert response.status_code == 403

    def test_nobody_changes_their_own_role_or_country(self, client, world):
        admin = CountryAdminFactory(country=world["ESS"])
        data = edit_data(admin, first_name="Renamed", role="COUNTRY_OFFICER")

        login(client, admin).post(reverse("user_edit", args=[admin.pk]), data)

        admin.refresh_from_db()
        assert (admin.first_name, admin.role) == ("Renamed", "COUNTRY_ADMIN")

    def test_changing_your_own_password_keeps_you_signed_in(self, client, world):
        hq = LEPAdminFactory()
        data = edit_data(hq, password1=NEW_PASSWORD, password2=NEW_PASSWORD)

        login(client, hq).post(reverse("user_edit", args=[hq.pk]), data)

        assert client.get(reverse("user_list")).status_code == 200

    def test_deactivate_and_reactivate(self, client, world):
        officer = world["officer"]
        admin = login(client, CountryAdminFactory(country=world["ESS"]))
        url = reverse("user_set_active", args=[officer.pk])

        admin.post(url, {"active": "0"})
        officer.refresh_from_db()
        assert not officer.is_active

        admin.post(url, {"active": "1"})
        officer.refresh_from_db()
        assert officer.is_active

    def test_nobody_deactivates_themselves(self, client, world):
        admin = CountryAdminFactory(country=world["ESS"])

        login(client, admin).post(reverse("user_set_active", args=[admin.pk]), {"active": "0"})

        admin.refresh_from_db()
        assert admin.is_active

    def test_set_active_needs_post(self, client, world):
        response = login(client, LEPAdminFactory()).get(
            reverse("user_set_active", args=[world["officer"].pk])
        )

        assert response.status_code == 405

    def test_detail_page_offers_edit_and_deactivate(self, client, world):
        officer = world["officer"]

        text = page_text(
            login(client, CountryAdminFactory(country=world["ESS"])).get(
                reverse("user_detail", args=[officer.pk])
            )
        )

        assert reverse("user_edit", args=[officer.pk]) in text
        assert reverse("user_set_active", args=[officer.pk]) in text
        assert 'data-confirm-title="Deactivate' in text

    def test_only_lep_admins_are_asked_for_a_country(self, client, world):
        hq_page = page_text(login(client, LEPAdminFactory()).get(reverse("user_create")))
        admin = CountryAdminFactory(country=world["ESS"])
        country_page = page_text(login(client, admin).get(reverse("user_create")))

        assert 'name="country"' in hq_page and 'value="LEP_ADMIN"' in hq_page
        assert 'name="country"' not in country_page and 'value="LEP_ADMIN"' not in country_page
        assert "Create an account in Essos." in country_page
