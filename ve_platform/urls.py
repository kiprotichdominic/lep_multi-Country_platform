from django.contrib import admin
from django.templatetags.static import static
from django.urls import include, path
from django.views import defaults
from django.views.generic import RedirectView

from api.exceptions import json_not_found, json_server_error

urlpatterns = [
    # Browsers ask for /favicon.ico on pages without an icon link (admin console, API docs).
    path("favicon.ico", RedirectView.as_view(url=static("favicon.ico"))),
    path("admin/", admin.site.urls),
    path("api/", include("api.urls")),
    path("", include("core.urls")),
]


def handler404(request, exception):
    """JSON for API clients, the normal HTML page for browsers elsewhere."""
    if request.path.startswith("/api/"):
        return json_not_found(request, exception)
    return defaults.page_not_found(request, exception)


def handler500(request):
    if request.path.startswith("/api/"):
        return json_server_error(request)
    return defaults.server_error(request)
