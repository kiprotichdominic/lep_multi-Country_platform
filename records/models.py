import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from countries.models import Country, District, Program, TimeStampedModel
from countries.tenancy import TenantScopedQuerySet


class OperationalRecord(TimeStampedModel):
    """One beneficiary registration in one country: the core tenant-owned data.

    Integrity rules enforced by the database, not just the application:

    * the reference is unique within its country;
    * the district and program belong to the record's own country
      (composite foreign keys on PostgreSQL, see migration 0002);
    * reference and status are never empty;
    * countries, districts, programs and creators cannot be deleted while
      records point at them.

    Country-specific rules (reference format, allowed statuses and transitions,
    extra fields, registration date in the country's local "today") come from
    ``country.get_rules()`` and are applied by the records service.
    """

    # Exposed in URLs and the API instead of the sequential id, so record
    # identifiers cannot be enumerated and do not reveal volumes.
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    # No single-column index: the composite indexes below all lead with country.
    country = models.ForeignKey(
        Country, on_delete=models.PROTECT, related_name="records", db_index=False
    )
    beneficiary_reference = models.CharField(max_length=64)
    district = models.ForeignKey(District, on_delete=models.PROTECT, related_name="records")
    program = models.ForeignKey(Program, on_delete=models.PROTECT, related_name="records")
    status = models.CharField(max_length=30)
    registration_date = models.DateField()
    extra_data = models.JSONField(default=dict, blank=True)
    # Configuration version in force when the record was created.
    rules_version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_records",
        help_text="Users are deactivated, not deleted, so authorship is never lost.",
    )

    objects = TenantScopedQuerySet.as_manager()

    # Declared for type checkers; Django adds these at runtime.
    country_id: int
    district_id: int
    program_id: int

    class Meta(TimeStampedModel.Meta):
        ordering = ["-registration_date", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["country", "beneficiary_reference"],
                name="record_unique_reference_per_country",
                violation_error_message="A record with this reference already exists in this "
                "country.",
            ),
            models.CheckConstraint(
                condition=~Q(beneficiary_reference=""),
                name="record_reference_not_empty",
            ),
            models.CheckConstraint(
                condition=~Q(status=""),
                name="record_status_not_empty",
            ),
        ]
        # Every common query filters by country first, so country leads each index.
        indexes = [
            models.Index(fields=["country", "status"], name="record_country_status_idx"),
            models.Index(
                fields=["country", "-registration_date"], name="record_country_regdate_idx"
            ),
            models.Index(fields=["country", "program"], name="record_country_program_idx"),
            models.Index(fields=["country", "district"], name="record_country_district_idx"),
        ]

    def __str__(self) -> str:
        return self.beneficiary_reference

    def save(self, *args, **kwargs):
        # Cross-country references are rejected on every database, not only on
        # PostgreSQL where the composite foreign keys also enforce it.
        self._check_same_country()
        super().save(*args, **kwargs)

    def clean(self):
        super().clean()
        self._check_same_country()

    def _check_same_country(self) -> None:
        errors = {}
        if self.district_id and self.country_id and self.district.country_id != self.country_id:
            errors["district"] = "District does not belong to the record's country."
        if self.program_id and self.country_id and self.program.country_id != self.country_id:
            errors["program"] = "Program does not belong to the record's country."
        if errors:
            raise ValidationError(errors)
