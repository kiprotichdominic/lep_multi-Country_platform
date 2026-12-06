"""Tier 3 customisation: a country can plug in its own workflow class."""

import datetime

import pytest
from django.core.exceptions import ValidationError

from accounts.tests.factories import UserFactory
from countries.tests.factories import CountryFactory, DistrictFactory, ProgramFactory
from records.services import InvalidTransition, change_status, create_record
from records.tests.factories import OperationalRecordFactory
from records.workflows import (
    ConfigWorkflow,
    get_workflow,
    register_workflow,
    unregister_workflow,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def custom_country():
    country = CountryFactory(code="TST", timezone="UTC")
    DistrictFactory(country=country, code="D1")
    ProgramFactory(country=country, code="P1")
    return country


@pytest.fixture
def custom_workflow():
    """Registers a workflow for TST that logs transitions and forbids rejection."""
    calls = []

    @register_workflow("TST")
    class StrictWorkflow(ConfigWorkflow):
        def validate_create(self, data, errors):
            if not data["beneficiary_reference"].endswith("7"):
                errors.setdefault("beneficiary_reference", []).append("TST references end in 7.")

        def allowed_transitions(self, user, record):
            return tuple(s for s in super().allowed_transitions(user, record) if s != "rejected")

        def on_transition(self, record, from_status, to_status, user):
            calls.append((record.beneficiary_reference, from_status, to_status))

    yield StrictWorkflow, calls
    unregister_workflow("TST")


def test_countries_use_config_workflow_by_default():
    assert type(get_workflow(CountryFactory())) is ConfigWorkflow


def test_registered_override_is_used_only_for_its_country(custom_country, custom_workflow):
    workflow_class, _ = custom_workflow

    assert isinstance(get_workflow(custom_country), workflow_class)
    assert type(get_workflow(CountryFactory())) is ConfigWorkflow


def test_override_adds_create_checks(custom_country, custom_workflow):
    officer = UserFactory(country=custom_country)
    common = {
        "district_code": "D1",
        "program_code": "P1",
        "registration_date": datetime.date(2020, 1, 1),
    }

    with pytest.raises(ValidationError) as exc:
        create_record(user=officer, beneficiary_reference="TST-000001", **common)
    assert "end in 7" in exc.value.message_dict["beneficiary_reference"][0]

    assert create_record(user=officer, beneficiary_reference="TST-000007", **common).pk


def test_override_can_restrict_transitions_and_react_to_them(custom_country, custom_workflow):
    _, calls = custom_workflow
    record = OperationalRecordFactory(country=custom_country, beneficiary_reference="TST-000007")
    officer = record.created_by

    with pytest.raises(InvalidTransition):
        change_status(user=officer, record=record, new_status="rejected")
    change_status(user=officer, record=record, new_status="verified")

    assert calls == [("TST-000007", "registered", "verified")]


def test_only_config_workflow_subclasses_can_be_registered():
    with pytest.raises(TypeError):
        register_workflow("BAD")(object)
