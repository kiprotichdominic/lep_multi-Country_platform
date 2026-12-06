"""Role-based access for API endpoints.

Two layers decide what a caller gets:

1. **Role (these classes):** may this kind of user call the endpoint at all?
   If not, ``403 permission_denied``. The role is public knowledge to the
   caller, so refusing reveals nothing about other countries.
2. **Country (CountryScopedMixin):** which rows may they see? Rows outside the
   caller's country are simply absent, so lookups return 404.

Roles are read from the database on every request (tokens carry only the
user id), so a role change applies immediately.
"""

from rest_framework.permissions import BasePermission


class IsLEPAdmin(BasePermission):
    message = "Only LEP Administrators can access this."

    def has_permission(self, request, view) -> bool:
        user = request.user
        return bool(user and user.is_authenticated and getattr(user, "is_lep_admin", False))


class IsLEPAdminOrCountryAdmin(BasePermission):
    message = "Only LEP Administrators and Country Administrators can access this."

    def has_permission(self, request, view) -> bool:
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and (getattr(user, "is_lep_admin", False) or getattr(user, "is_country_admin", False))
        )
