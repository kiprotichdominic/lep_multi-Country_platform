"""The Django admin is an LEP platform-operator console.

Country Administrators and Officers work through the API and web UI, which are
scoped to their country. They are refused here even if ``is_staff`` is ticked
on their account by mistake: access is decided by ``role``, not by the staff
flag alone.
"""

from django.contrib.admin.apps import AdminConfig
from django.contrib.admin.sites import AdminSite


class LEPAdminSite(AdminSite):
    site_header = "LEP platform administration"
    site_title = "LEP admin"
    index_title = "Platform configuration"

    def login(self, request, extra_context=None):
        # Same login limits as the API and web login.
        if request.method == "POST":
            # Imported here: this module is loaded while Django's app registry is
            # still being built, before views and DRF can be imported.
            from api.throttling import login_wait_seconds
            from core.views import too_many_attempts

            wait = login_wait_seconds(request)
            if wait:
                return too_many_attempts(request, wait)
        return super().login(request, extra_context)

    def has_permission(self, request):
        user = request.user
        return bool(user.is_active and user.is_staff and getattr(user, "is_lep_admin", False))


class LEPAdminConfig(AdminConfig):
    """Replaces django.contrib.admin in INSTALLED_APPS so `admin.site` is LEPAdminSite."""

    default_site = "core.admin_site.LEPAdminSite"
