"""Workflow behaviour per country: configuration first, code only when needed.

Every country runs ``ConfigWorkflow``, which takes everything from the country's
configuration (statuses, transitions, initial status). A country whose process
cannot be expressed as configuration registers a subclass for its code::

    @register_workflow("ULT")
    class UlthosWorkflow(ConfigWorkflow):
        def on_transition(self, record, from_status, to_status, user):
            notify_national_registry(record)

Shared code never branches on country names; it always asks
``get_workflow(country)``. This is tier 3 of country customisation
(docs/ARCHITECTURE.md §5.3).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from countries.models import Country
    from countries.rules import CountryRules
    from records.models import OperationalRecord


class ConfigWorkflow:
    """Default workflow: behaviour comes entirely from the country's rules."""

    def __init__(self, country: Country):
        self.country = country
        self.rules: CountryRules = country.get_rules()

    def initial_status(self) -> str:
        return self.rules.initial_status

    def validate_create(self, data: dict[str, Any], errors: dict[str, list[str]]) -> None:
        """Hook: add country-specific create checks to ``errors``. Default: none."""

    def allowed_transitions(self, user: Any, record: OperationalRecord) -> tuple[str, ...]:
        """Statuses ``user`` may move ``record`` to.

        This is the single place to add who-may-do-what rules (e.g. only Country
        Admins verify, creators cannot approve their own records).
        """
        return self.rules.allowed_transitions(record.status)

    def on_transition(
        self, record: OperationalRecord, from_status: str, to_status: str, user: Any
    ) -> None:
        """Hook: side effects after a status change is saved. Default: none."""


_registry: dict[str, type[ConfigWorkflow]] = {}


def register_workflow(country_code: str):
    """Class decorator registering a workflow override for one country code."""

    def decorator(cls: type[ConfigWorkflow]) -> type[ConfigWorkflow]:
        if not issubclass(cls, ConfigWorkflow):
            raise TypeError("Workflow overrides must subclass ConfigWorkflow.")
        _registry[country_code] = cls
        return cls

    return decorator


def unregister_workflow(country_code: str) -> None:
    _registry.pop(country_code, None)


def get_workflow(country: Country) -> ConfigWorkflow:
    return _registry.get(country.code, ConfigWorkflow)(country)
