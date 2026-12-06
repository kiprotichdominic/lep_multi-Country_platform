"""Template context shared by every page."""

from countries.models import Country


def navigation(request):
    """Countries for the sidebar: all for LEP Administrators, their own for country users."""
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {}
    countries = Country.objects.for_user(user).filter(is_active=True).order_by("name")
    return {"nav_countries": countries.only("id", "code", "name")}
