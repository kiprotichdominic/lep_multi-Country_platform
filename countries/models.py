from django.db import models

from .validators import country_code_validator, currency_code_validator, validate_timezone


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Country(TimeStampedModel):
    """
    A tenant: one country LEP operates in.
    Every tenant-owned row in the platform references a Country; that foreign
    key is the basis of data isolation. New countries are added as rows, never
    as code.
    """

    code = models.CharField(
        max_length=3,
        unique=True,
        validators=[country_code_validator],
        help_text="Stable short identifier, e.g. WES. Used in references and URLs.",
    )
    name = models.CharField(max_length=100, unique=True)
    is_active = models.BooleanField(
        default=True,
        help_text="Inactive countries are kept for history but excluded from operations.",
    )
    timezone = models.CharField(
        max_length=64,
        default="UTC",
        validators=[validate_timezone],
        help_text="IANA timezone used for local dates and display, e.g. Africa/Nairobi.",
    )
    currency = models.CharField(
        max_length=3,
        validators=[currency_code_validator],
        help_text="Three-letter currency code, e.g. USD.",
    )

    class Meta(TimeStampedModel.Meta):
        ordering = ["name"]
        verbose_name_plural = "countries"

    def __str__(self) -> str:
        return f"{self.name} ({self.code})"
