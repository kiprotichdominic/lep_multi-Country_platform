from django.urls import include, path, re_path

from .exceptions import json_not_found

app_name = "api"

urlpatterns = [
    path("v1/", include("api.v1.urls")),
    # Unknown API URLs get the JSON error envelope in every environment, including
    # DEBUG mode (where Django would otherwise show its HTML debug page).
    re_path(r"^.*$", json_not_found, name="not_found"),
]
