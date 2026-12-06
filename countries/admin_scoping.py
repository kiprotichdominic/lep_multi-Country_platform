"""
Country scoping for the Django admin (defence in depth).
The admin site only admits LEP Administrators (core.admin_site), who see every
country anyway. These mixins make the admin go through the same
``for_user()`` scoping as the API regardless, so that relaxing the admin gate
in future could never expose another country's data.
"""


class TenantScopedAdminMixin:
    """Lists, change pages and foreign-key dropdowns only show visible countries."""

    def get_queryset(self, request):
        return super().get_queryset(request).for_user(request.user)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        related_objects = db_field.remote_field.model._default_manager
        if "queryset" not in kwargs and hasattr(related_objects, "for_user"):
            kwargs["queryset"] = related_objects.for_user(request.user)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)
