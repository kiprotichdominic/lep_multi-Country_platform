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

    def has_permission(self, request):
        user = request.user
        return bool(user.is_active and user.is_staff and getattr(user, "is_lep_admin", False))


class LEPAdminConfig(AdminConfig):
    """Replaces django.contrib.admin in INSTALLED_APPS so `admin.site` is LEPAdminSite."""

    default_site = "core.admin_site.LEPAdminSite"
