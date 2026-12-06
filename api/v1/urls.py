from django.urls import path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework.routers import SimpleRouter
from rest_framework_simplejwt.views import (
    TokenBlacklistView,
    TokenObtainPairView,
    TokenRefreshView,
)

from . import views

app_name = "v1"

# SimpleRouter (not DefaultRouter): no browsable root view listing every endpoint.
router = SimpleRouter()
router.register("countries", views.CountryViewSet, basename="country")
router.register("records", views.RecordViewSet, basename="record")
router.register("users", views.UserViewSet, basename="user")

urlpatterns = [
    # Authentication (JWT). Refresh tokens rotate; used ones are blacklisted.
    path("auth/token/", TokenObtainPairView.as_view(), name="token_obtain"),
    path("auth/token/refresh/", TokenRefreshView.as_view(), name="token_refresh"),
    path("auth/token/blacklist/", TokenBlacklistView.as_view(), name="token_blacklist"),
    path("me/", views.MeView.as_view(), name="me"),
    # Dashboards
    path("dashboard/", views.ConsolidatedDashboardView.as_view(), name="dashboard"),
    path(
        "countries/<int:pk>/dashboard/",
        views.CountryDashboardView.as_view(),
        name="country-dashboard",
    ),
    # OpenAPI schema and interactive docs.
    path("schema/", SpectacularAPIView.as_view(), name="schema"),
    path("docs/", SpectacularSwaggerView.as_view(url_name="api:v1:schema"), name="docs"),
    *router.urls,
]
