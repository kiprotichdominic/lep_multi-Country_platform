"""Rate limits and abuse protection: each limit is hit on purpose."""

import pytest
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APIClient
from rest_framework.throttling import SimpleRateThrottle

from accounts.tests.factories import LEPAdminFactory, UserFactory
from countries.tests.factories import DistrictFactory, ProgramFactory

pytestmark = pytest.mark.django_db

TOKEN = reverse("api:v1:token_obtain")
RECORDS = reverse("api:v1:record-list")
PASSWORD = "pass-for-tests-only"  # noqa: S105 - factory default


@pytest.fixture
def rates(monkeypatch):
    """Override rate limits for one test (DRF reads them from a class attribute)."""

    def set_rates(**overrides):
        merged = {**SimpleRateThrottle.THROTTLE_RATES, **overrides}
        monkeypatch.setattr(SimpleRateThrottle, "THROTTLE_RATES", merged)

    return set_rates


def login(api, username, password="wrong", ip="10.0.0.1", **headers):
    body = {"username": username, "password": password}
    return api.post(TOKEN, body, format="json", REMOTE_ADDR=ip, **headers)


def assert_throttled(response):
    assert response.status_code == 429
    error = response.json()["error"]
    assert error["code"] == "throttled"
    assert error["details"]["retry_after"] > 0
    assert int(response["Retry-After"]) > 0


class TestLoginLimits:
    def test_sixth_attempt_from_one_ip_is_refused(self):
        UserFactory(username="essos_officer")
        api = APIClient()

        attempts = [login(api, "essos_officer") for _ in range(5)]
        sixth = login(api, "essos_officer")

        assert all(r.status_code == 401 for r in attempts)
        assert_throttled(sixth)

    def test_even_the_right_password_waits_once_limited(self):
        UserFactory(username="essos_officer")
        api = APIClient()
        for _ in range(5):
            login(api, "essos_officer")

        assert login(api, "essos_officer", PASSWORD).status_code == 429

    def test_other_ips_are_not_affected(self):
        UserFactory(username="essos_officer")
        api = APIClient()
        for _ in range(5):
            login(api, "someone_else", ip="10.0.0.1")

        assert login(api, "essos_officer", PASSWORD, ip="10.0.0.2").status_code == 200

    def test_spoofed_forwarded_for_header_does_not_reset_the_limit(self):
        api = APIClient()

        responses = [login(api, "victim", HTTP_X_FORWARDED_FOR=f"203.0.113.{n}") for n in range(6)]

        assert_throttled(responses[-1])

    def test_one_account_is_protected_from_many_ips(self):
        UserFactory(username="essos_officer")
        api = APIClient()

        attempts = [login(api, "essos_officer", ip=f"10.0.1.{n}") for n in range(10)]
        eleventh = login(api, "essos_officer", ip="10.0.1.99")

        assert all(r.status_code == 401 for r in attempts)
        assert_throttled(eleventh)
        assert login(api, "another_user", ip="10.0.1.100").status_code == 401  # not blocked

    def test_username_limit_ignores_case_and_spaces(self):
        api = APIClient()
        variants = ["Victim", "VICTIM", " victim ", "victim", "vIcTiM"]

        for n in range(10):
            login(api, variants[n % len(variants)], ip=f"10.0.2.{n}")

        assert_throttled(login(api, "victim", ip="10.0.2.99"))

    def test_refusals_are_logged(self, caplog):
        api = APIClient()
        for _ in range(6):
            login(api, "victim")

        assert "Rate limit hit: scope=auth" in caplog.text


class TestApiLimits:
    def test_authenticated_requests_are_limited_per_user(self, rates):
        rates(user="3/min")
        busy, other = APIClient(), APIClient()
        busy.force_authenticate(UserFactory())
        other.force_authenticate(UserFactory())

        responses = [busy.get(reverse("api:v1:me")) for _ in range(4)]

        assert [r.status_code for r in responses] == [200, 200, 200, 429]
        assert other.get(reverse("api:v1:me")).status_code == 200

    def test_anonymous_requests_are_limited_per_ip(self, rates):
        rates(anon="2/min", auth="100/min")
        api = APIClient()

        codes = [login(api, f"user{n}").status_code for n in range(3)]

        assert codes == [401, 401, 429]

    def test_record_creation_has_its_own_stricter_limit(self, rates):
        rates(record_create="2/min")
        officer = UserFactory(country__code="ESS", country__timezone="UTC")
        DistrictFactory(country=officer.country, code="MEE")
        ProgramFactory(country=officer.country, code="CASH")
        api = APIClient()
        api.force_authenticate(officer)
        body = {"district": "MEE", "program": "CASH", "registration_date": "2026-01-01"}

        created = [api.post(RECORDS, body, format="json") for _ in range(2)]
        third = api.post(RECORDS, body, format="json")

        assert [r.status_code for r in created] == [201, 201]
        assert_throttled(third)
        assert api.get(RECORDS).status_code == 200  # reading is not limited by it


class TestHtmlLogins:
    @pytest.mark.parametrize("url_name", ["login", "admin:login"])
    def test_web_and_admin_logins_share_the_limits(self, client, url_name):
        url = reverse(url_name)

        responses = [
            client.post(url, {"username": "victim", "password": "wrong"}) for _ in range(6)
        ]

        assert all(r.status_code == 200 for r in responses[:5])  # form re-shown
        assert responses[5].status_code == 429
        assert int(responses[5]["Retry-After"]) > 0
        assert b"Too many attempts" in responses[5].content

    def test_api_attempts_count_towards_the_web_login(self, client):
        api = APIClient()
        for _ in range(5):
            login(api, "victim", ip="127.0.0.1")

        response = client.post(reverse("login"), {"username": "victim", "password": "x"})

        assert response.status_code == 429


class TestCors:
    @override_settings(CORS_ALLOWED_ORIGINS=["https://hq.lep.example.org"])
    def test_allowed_origin_may_call_the_api(self):
        api = APIClient()
        api.force_authenticate(LEPAdminFactory())

        allowed = api.get(reverse("api:v1:me"), HTTP_ORIGIN="https://hq.lep.example.org")
        other = api.get(reverse("api:v1:me"), HTTP_ORIGIN="https://evil.example.com")

        assert allowed["Access-Control-Allow-Origin"] == "https://hq.lep.example.org"
        assert "Access-Control-Allow-Origin" not in other

    def test_no_cross_origin_access_by_default(self):
        api = APIClient()
        api.force_authenticate(LEPAdminFactory())

        response = api.get(reverse("api:v1:me"), HTTP_ORIGIN="https://anywhere.example.com")

        assert "Access-Control-Allow-Origin" not in response
