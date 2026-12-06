from io import StringIO

import pytest
from django.contrib.auth import authenticate
from django.core.management import CommandError, call_command
from django.db.models import Count

from accounts.models import Role, User
from core.management.commands.seed_demo import DEMO_COUNTRIES
from countries.models import Country
from records.models import OperationalRecord
from records.services import local_today

pytestmark = pytest.mark.django_db

EXPECTED_COUNTS = {"WES": 120, "ESS": 85, "ULT": 95}


def seed(**options):
    out = StringIO()
    call_command("seed_demo", force=True, stdout=out, **options)
    return out.getvalue()


def record_counts():
    return dict(
        OperationalRecord.objects.values_list("country__code").annotate(n=Count("id")).order_by()
    )


def test_refuses_to_run_with_debug_off_unless_forced():
    # The test settings have DEBUG=False, like a shared or production environment.
    with pytest.raises(CommandError, match="DEBUG off"):
        call_command("seed_demo", stdout=StringIO())

    assert not Country.objects.exists()


def test_creates_countries_users_and_the_illustrative_record_counts():
    output = seed(password="s3cret-demo")

    assert record_counts() == EXPECTED_COUNTS
    assert set(Country.objects.values_list("code", flat=True)) == set(EXPECTED_COUNTS)
    assert "Demo data ready." in output

    lep = User.objects.get(username="lep_admin")
    assert (lep.role, lep.country, lep.is_staff, lep.is_superuser) == (
        Role.LEP_ADMIN,
        None,
        True,
        True,
    )
    for spec in DEMO_COUNTRIES:
        slug = spec["name"].lower()
        admin = User.objects.get(username=f"{slug}_admin")
        officer = User.objects.get(username=f"{slug}_officer")
        assert (admin.role, admin.country.code) == (Role.COUNTRY_ADMIN, spec["code"])
        assert (officer.role, officer.country.code) == (Role.COUNTRY_OFFICER, spec["code"])
        assert not admin.is_staff and not officer.is_staff  # no admin console for countries
    assert authenticate(username="essos_officer", password="s3cret-demo") is not None


def test_every_record_satisfies_its_countrys_rules():
    seed()

    for country in Country.objects.all():
        rules = country.get_rules()
        today = local_today(country)
        records = list(OperationalRecord.objects.filter(country=country))
        references = [r.beneficiary_reference for r in records]

        assert len(set(references)) == len(records)
        expected = [f"{country.code}-{n:06d}" for n in range(1, len(records) + 1)]
        assert sorted(references) == expected
        for record in records:
            assert record.status in rules.statuses
            assert record.district.country_id == country.pk
            assert record.program.country_id == country.pk
            assert record.registration_date <= today
            for name, spec in rules.extra_fields.items():
                if spec.required:
                    assert name in record.extra_data
            assert set(record.extra_data) <= set(rules.extra_fields)


def test_country_specific_setup_is_visible_in_the_data():
    seed()

    ulthos = set(
        OperationalRecord.objects.filter(country__code="ULT").values_list("status", flat=True)
    )
    westeros = set(
        OperationalRecord.objects.filter(country__code="WES").values_list("status", flat=True)
    )

    assert "pending_review" in ulthos  # Ulthos uses the review workflow
    assert "pending_review" not in westeros
    assert {"registered", "verified", "enrolled"} <= westeros
    assert Country.objects.get(code="ULT").configuration.workflow == "with_review"


def test_running_again_adds_nothing_and_keeps_passwords():
    seed(password="first-password")

    output = seed(password="second-password")

    assert record_counts() == EXPECTED_COUNTS
    assert User.objects.filter(username__endswith="_officer").count() == 3
    assert authenticate(username="lep_admin", password="first-password") is not None
    assert "Added" in output


def test_tops_up_a_country_that_is_missing_records():
    seed()
    newest_ids = OperationalRecord.objects.filter(country__code="ESS").order_by("-id")[:10]
    OperationalRecord.objects.filter(id__in=list(newest_ids.values_list("id", flat=True))).delete()

    output = seed()

    assert record_counts() == EXPECTED_COUNTS
    essos_line = next(line for line in output.splitlines() if line.startswith("Essos"))
    assert essos_line.split()[1:3] == ["85", "10"]  # total 85, 10 added back
