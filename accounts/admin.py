from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin

from countries.admin_scoping import TenantScopedAdminMixin

from .models import User


@admin.register(User)
class UserAdmin(TenantScopedAdminMixin, DjangoUserAdmin):
    list_display = ["username", "email", "role", "country", "is_active", "is_staff"]
    list_filter = ["role", "country", "is_active", "is_staff"]
    list_select_related = ["country"]
    search_fields = ["username", "email", "first_name", "last_name"]

    fieldsets = (
        *DjangoUserAdmin.fieldsets,
        ("LEP access", {"fields": ("role", "country")}),
    )
    add_fieldsets = (
        *DjangoUserAdmin.add_fieldsets,
        ("LEP access", {"fields": ("role", "country")}),
    )
