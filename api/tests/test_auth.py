"""JWT authentication: obtaining, using, refreshing and revoking tokens."""

from datetime import timedelta

import pytest
from django.urls import reverse
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from accounts.tests.factories import LEPAdminFactory, UserFactory

pytestmark = pytest.mark.django_db

PASSWORD = "pass-for-tests-only"  # noqa: S105 - factory default
ME = reverse("api:v1:me")
TOKEN = reverse("api:v1:token_obtain")
REFRESH = reverse("api:v1:token_refresh")
BLACKLIST = reverse("api:v1:token_blacklist")


@pytest.fixture
def api():
    return APIClient()


def obtain(api, username, password=PASSWORD):
    return api.post(TOKEN, {"username": username, "password": password}, format="json")


def bearer(api, access):
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
    return api


class TestObtainToken:
    def test_valid_credentials_return_access_and_refresh(self, api):
        user = UserFactory(username="essos_officer")

        response = obtain(api, "essos_officer")

        assert response.status_code == 200
        assert set(response.json()) == {"access", "refresh"}
        user.refresh_from_db()
        assert user.last_login is not None

    @pytest.mark.parametrize(
        ("username", "password"), [("essos_officer", "wrong"), ("nobody", PASSWORD)]
    )
    def test_bad_credentials_get_the_same_generic_401(self, api, username, password):
        UserFactory(username="essos_officer")

        response = obtain(api, username, password)

        assert response.status_code == 401
        assert response.json() == {
            "error": {
                "code": "authentication_failed",
                "message": "No active account found with the given credentials",
                "details": None,
            }
        }

    def test_inactive_user_gets_no_token(self, api):
        UserFactory(username="gone", is_active=False)

        assert obtain(api, "gone").status_code == 401

    def test_only_json_is_accepted(self, api):
        UserFactory(username="essos_officer")

        response = api.post(TOKEN, {"username": "essos_officer", "password": PASSWORD})

        assert response.status_code == 415
        assert response.json()["error"]["code"] == "unsupported_media_type"


class TestUsingTokens:
    def test_me_requires_authentication(self, api):
        response = api.get(ME)

        assert response.status_code == 401
        assert response.json()["error"]["code"] == "not_authenticated"
        assert response["WWW-Authenticate"].startswith("Bearer")

    def test_me_returns_profile_without_sensitive_fields(self, api):
        user = UserFactory(username="essos_officer", country__code="ESS")
        access = obtain(api, "essos_officer").json()["access"]

        response = bearer(api, access).get(ME)

        assert response.status_code == 200
        body = response.json()
        assert body["username"] == "essos_officer"
        assert body["role"] == "COUNTRY_OFFICER"
        assert body["country"] == {"id": user.country.pk, "code": "ESS", "name": user.country.name}
        assert not {"password", "is_superuser", "is_staff", "user_permissions"} & set(body)

    def test_lep_admin_has_no_country(self, api):
        LEPAdminFactory(username="hq")
        access = obtain(api, "hq").json()["access"]

        assert bearer(api, access).get(ME).json()["country"] is None

    def test_session_login_also_works(self, api):
        api.force_login(UserFactory())

        assert api.get(ME).status_code == 200

    def test_expired_token_is_rejected(self, api):
        token = AccessToken.for_user(UserFactory())
        token.set_exp(lifetime=-timedelta(seconds=1))

        response = bearer(api, str(token)).get(ME)

        assert response.status_code == 401
        assert response.json()["error"]["code"] == "token_not_valid"

    def test_tampered_token_is_rejected(self, api):
        access = str(AccessToken.for_user(UserFactory()))

        response = bearer(api, access[:-4] + "abcd").get(ME)

        assert response.status_code == 401
        assert response.json()["error"]["code"] == "token_not_valid"

    def test_token_stops_working_when_user_is_deactivated(self, api):
        user = UserFactory()
        access = str(AccessToken.for_user(user))
        user.is_active = False
        user.save()

        assert bearer(api, access).get(ME).status_code == 401

    def test_role_changes_apply_without_a_new_token(self, api):
        # Tokens carry only the user id: role and country come from the database.
        user = UserFactory()
        access = str(AccessToken.for_user(user))
        user.role, user.country = "LEP_ADMIN", None
        user.save()

        assert bearer(api, access).get(ME).json()["role"] == "LEP_ADMIN"


class TestRefreshAndRevoke:
    def test_refresh_rotates_and_old_refresh_cannot_be_reused(self, api):
        UserFactory(username="essos_officer")
        first = obtain(api, "essos_officer").json()

        rotated = api.post(REFRESH, {"refresh": first["refresh"]}, format="json")
        replay = api.post(REFRESH, {"refresh": first["refresh"]}, format="json")

        assert rotated.status_code == 200
        assert set(rotated.json()) == {"access", "refresh"}
        assert rotated.json()["refresh"] != first["refresh"]
        assert replay.status_code == 401
        assert replay.json()["error"]["code"] == "token_not_valid"

    def test_blacklisted_refresh_token_is_revoked(self, api):
        UserFactory(username="essos_officer")
        refresh = obtain(api, "essos_officer").json()["refresh"]

        logout = api.post(BLACKLIST, {"refresh": refresh}, format="json")
        reuse = api.post(REFRESH, {"refresh": refresh}, format="json")

        assert logout.status_code == 200
        assert reuse.status_code == 401
