from django.contrib.auth.models import AbstractUser, UserManager
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from countries.tenancy import TenantScopedQuerySet


class Role(models.TextChoices):
    LEP_ADMIN = "LEP_ADMIN", "LEP Administrator"
    COUNTRY_ADMIN = "COUNTRY_ADMIN", "Country Administrator"
    COUNTRY_OFFICER = "COUNTRY_OFFICER", "Country Officer"


COUNTRY_ROLES = (Role.COUNTRY_ADMIN, Role.COUNTRY_OFFICER)


class LEPUserManager(UserManager.from_queryset(TenantScopedQuerySet)):
    def create_superuser(self, username, email=None, password=None, **extra_fields):
        # Superusers operate the whole platform, so they are LEP Admins with no
        # country. Without this, `createsuperuser` would violate the
        # role/country constraint.
        extra_fields.setdefault("role", Role.LEP_ADMIN)
        extra_fields.setdefault("country", None)
        return super().create_superuser(username, email, password, **extra_fields)


class User(AbstractUser):
    """Platform user with exactly one role.

    Country roles are bound to exactly one country; LEP Admins belong to none.
    The rule is enforced in the database (CheckConstraint) and in clean() for
    friendly form errors.
    """

    role = models.CharField(max_length=20, choices=Role.choices)
    country = models.ForeignKey(
        "countries.Country",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="users",
        help_text="Required for country roles; must be empty for LEP Administrators.",
    )
    # Django adds `<fk>_id` at runtime; declared here so type checkers know it.
    country_id: int | None

    objects = LEPUserManager()

    class Meta:
        constraints = [
            models.CheckConstraint(
                name="user_role_country_consistent",
                condition=(
                    Q(role=Role.LEP_ADMIN, country__isnull=True)
                    | Q(role__in=COUNTRY_ROLES, country__isnull=False)
                ),
                violation_error_message=(
                    "LEP Administrators must not have a country; "
                    "country roles must have exactly one."
                ),
            ),
        ]
        indexes = [
            models.Index(fields=["country", "role"], name="user_country_role_idx"),
        ]

    def clean(self):
        super().clean()
        if self.role == Role.LEP_ADMIN and self.country_id is not None:
            raise ValidationError({"country": "LEP Administrators cannot be assigned a country."})
        if self.role in COUNTRY_ROLES and self.country_id is None:
            raise ValidationError({"country": "Country roles must be assigned a country."})

    @property
    def is_lep_admin(self) -> bool:
        return self.role == Role.LEP_ADMIN

    @property
    def is_country_admin(self) -> bool:
        return self.role == Role.COUNTRY_ADMIN

    @property
    def is_country_officer(self) -> bool:
        return self.role == Role.COUNTRY_OFFICER
