from django.core.exceptions import ObjectDoesNotExist
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from .presets import (
    DEFAULT_REFERENCE_DIGITS,
    DEFAULT_WORKFLOW,
    MAX_REFERENCE_DIGITS,
    MIN_REFERENCE_DIGITS,
    WORKFLOW_CHOICES,
    build_effective_settings,
    reference_example,
)
from .rules import CountryRules
from .tenancy import CountryQuerySet, TenantScopedQuerySet
from .validators import (
    country_code_validator,
    currency_code_validator,
    reference_data_code_validator,
    validate_timezone,
)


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

    objects = CountryQuerySet.as_manager()

    class Meta(TimeStampedModel.Meta):
        ordering = ["name"]
        verbose_name_plural = "countries"

    def __str__(self) -> str:
        return f"{self.name} ({self.code})"

    def get_rules(self) -> CountryRules:
        """This country's effective rules.

        A country without a configuration row runs on the standard workflow,
        a <CODE>-000000 reference format and no extra fields.
        """
        try:
            settings = self.configuration.effective_settings()
        except ObjectDoesNotExist:
            settings = build_effective_settings(self.code)
        return CountryRules.from_settings(settings)

    def reference_format(self) -> tuple[str, int]:
        """(prefix, digits) of this country's beneficiary references."""
        try:
            config = self.configuration
        except ObjectDoesNotExist:
            return self.code, DEFAULT_REFERENCE_DIGITS
        return config.reference_prefix or self.code, config.reference_digits

    def reference_example(self) -> str:
        """A valid-looking beneficiary reference, for help texts and error messages."""
        return reference_example(*self.reference_format())


class CountryConfiguration(TimeStampedModel):
    """A country's operational rules, assembled from predefined options only.

    Nothing here is free-form: the workflow comes from a reviewed preset, the
    reference format is a prefix plus a digit count (the regex is generated),
    and extra record fields are picked from a fixed catalogue. See
    countries.presets. ``version`` increases whenever any choice changes, so
    records and audits can tell which rule set was in force.
    """

    TRACKED_FIELDS = (
        "workflow",
        "reference_prefix",
        "reference_digits",
        "extra_fields",
        "required_fields",
    )

    country = models.OneToOneField(Country, on_delete=models.CASCADE, related_name="configuration")
    workflow = models.CharField(
        max_length=50,
        choices=WORKFLOW_CHOICES,
        default=DEFAULT_WORKFLOW,
        help_text="Status workflow records follow in this country.",
    )
    reference_prefix = models.CharField(
        max_length=10,
        blank=True,
        validators=[reference_data_code_validator],
        help_text="Beneficiary reference prefix. Leave blank to use the country code.",
    )
    reference_digits = models.PositiveSmallIntegerField(
        default=DEFAULT_REFERENCE_DIGITS,
        validators=[
            MinValueValidator(MIN_REFERENCE_DIGITS),
            MaxValueValidator(MAX_REFERENCE_DIGITS),
        ],
        help_text="Number of digits after the prefix.",
    )
    # Lists of catalogue keys; edited through checkboxes, validated against the catalogue.
    extra_fields = models.JSONField(default=list, blank=True)
    required_fields = models.JSONField(default=list, blank=True)
    version = models.PositiveIntegerField(default=1, editable=False)

    objects = TenantScopedQuerySet.as_manager()

    class Meta(TimeStampedModel.Meta):
        verbose_name = "country configuration"

    def __str__(self) -> str:
        return f"Configuration for {self.country.code} (v{self.version})"

    def save(self, *args, **kwargs):
        # Invalid configuration must never reach the database, whatever the entry point.
        CountryRules.from_settings(self.effective_settings())
        if self.pk is not None:
            previous = (
                CountryConfiguration.objects.filter(pk=self.pk).values(*self.TRACKED_FIELDS).first()
            )
            current = {name: getattr(self, name) for name in self.TRACKED_FIELDS}
            if previous is not None and previous != current:
                self.version += 1
        super().save(*args, **kwargs)

    def clean(self):
        super().clean()
        CountryRules.from_settings(self.effective_settings())

    def effective_settings(self) -> dict:
        return build_effective_settings(
            self.country.code,
            workflow=self.workflow,
            reference_prefix=self.reference_prefix,
            reference_digits=self.reference_digits,
            extra_fields=self.extra_fields or [],
            required_fields=self.required_fields or [],
        )

    def reference_example(self) -> str:
        return reference_example(self.reference_prefix or self.country.code, self.reference_digits)


class CountryReferenceData(TimeStampedModel):
    """Shared shape of per-country lookup tables (districts, programs)."""

    # related_name resolves per subclass: country.districts, country.programs.
    country = models.ForeignKey(Country, on_delete=models.PROTECT, related_name="%(class)ss")
    code = models.CharField(
        max_length=10,
        validators=[reference_data_code_validator],
        help_text="Short code, unique within the country, e.g. MEE.",
    )
    name = models.CharField(max_length=100)

    objects = TenantScopedQuerySet.as_manager()

    class Meta(TimeStampedModel.Meta):
        abstract = True
        ordering = ["country__name", "name"]

    def __str__(self) -> str:
        return f"{self.name} ({self.country.code}-{self.code})"


class District(CountryReferenceData):
    class Meta(CountryReferenceData.Meta):
        constraints = [
            models.UniqueConstraint(fields=["country", "code"], name="district_unique_code"),
            models.UniqueConstraint(fields=["country", "name"], name="district_unique_name"),
            # Target of the composite FK (district_id, country_id) on records, which
            # makes "a record's district belongs to the record's country" a DB rule.
            models.UniqueConstraint(fields=["id", "country"], name="district_id_country_key"),
        ]


class Program(CountryReferenceData):
    is_active = models.BooleanField(
        default=True, help_text="Inactive programs keep their records but accept no new ones."
    )

    class Meta(CountryReferenceData.Meta):
        constraints = [
            models.UniqueConstraint(fields=["country", "code"], name="program_unique_code"),
            models.UniqueConstraint(fields=["country", "name"], name="program_unique_name"),
            # Target of the composite FK (program_id, country_id) on records.
            models.UniqueConstraint(fields=["id", "country"], name="program_id_country_key"),
        ]
