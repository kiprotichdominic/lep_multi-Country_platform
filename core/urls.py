from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("countries/", views.country_list, name="country_list"),
    path("countries/new/", views.country_create, name="country_create"),
    path("countries/<int:pk>/", views.country_dashboard, name="country_dashboard"),
    path("countries/<int:pk>/details/", views.country_detail, name="country_detail"),
    path("countries/<int:pk>/edit/", views.country_edit, name="country_edit"),
    path("countries/<int:pk>/active/", views.country_set_active, name="country_set_active"),
    path("records/", views.record_list, name="record_list"),
    path("records/new/", views.record_create, name="record_create"),
    path("records/<uuid:public_id>/", views.record_detail, name="record_detail"),
    path("users/", views.user_list, name="user_list"),
    path("health/", views.health, name="health"),
    path("accounts/login/", views.ThrottledLoginView.as_view(), name="login"),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
]
