from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator

country_code_validator = RegexValidator(
    regex=r"^[A-Z]{3}$",
    message="Country code must be exactly three uppercase letters (e.g. WES).",
)

currency_code_validator = RegexValidator(
    regex=r"^[A-Z]{3}$",
    message="Currency must be a three-letter ISO 4217 style code (e.g. USD).",
)

reference_data_code_validator = RegexValidator(
    regex=r"^[A-Z0-9]{2,10}$",
    message="Code must be 2-10 uppercase letters or digits (e.g. MEE).",
)


def validate_timezone(value: str) -> None:
    """Accept only IANA timezone names that the runtime can resolve."""
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValidationError(f"'{value}' is not a valid IANA timezone.") from exc
