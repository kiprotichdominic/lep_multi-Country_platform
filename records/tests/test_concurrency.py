"""
Real concurrent creates against PostgreSQL (each thread has its own connection).
SQLite allows one writer at a time, so these races cannot happen there; the
tests are skipped unless the suite runs on PostgreSQL (as in CI).
"""

import datetime
import threading

import pytest
from django.db import connection

from accounts.tests.factories import UserFactory
from countries.tests.factories import CountryFactory, DistrictFactory, ProgramFactory
from records import services
from records.models import OperationalRecord

pytestmark = [
    pytest.mark.skipif(
        connection.vendor != "postgresql", reason="needs concurrent writers (PostgreSQL)"
    ),
    # Threads use their own connections, so test data must really be committed.
    pytest.mark.django_db(transaction=True),
]


@pytest.fixture
def essos_officers():
    country = CountryFactory(code="ESS", timezone="UTC")
    DistrictFactory(country=country, code="MEE")
    ProgramFactory(country=country, code="CASH")
    return country, [UserFactory(country=country) for _ in range(10)]


def run_in_threads(target, count):
    """Run ``target(index)`` in ``count`` threads; return results and errors."""
    results, errors = [None] * count, []

    def worker(index):
        try:
            results[index] = target(index)
        except Exception as exc:  # noqa: BLE001 - collected and asserted below
            errors.append(exc)
        finally:
            connection.close()  # each thread opened its own connection

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    return results, errors


def create(user):
    return services.create_record(
        user=user,
        district_code="MEE",
        program_code="CASH",
        registration_date=datetime.date(2026, 1, 1),
    )


def test_second_creator_waits_while_first_holds_a_number(essos_officers, monkeypatch):
    """The country lock: B cannot pick a number until A has saved, so no collision."""
    country, officers = essos_officers
    a_has_number, release_a = threading.Event(), threading.Event()
    real_next_reference = services.next_reference
    b_done = threading.Event()

    def next_reference(country_):
        reference = real_next_reference(country_)
        if threading.current_thread().name == "A":
            a_has_number.set()
            release_a.wait(timeout=10)  # A holds its number (and the lock) here
        return reference

    monkeypatch.setattr(services, "next_reference", next_reference)
    results, errors = {}, []

    def run(name, officer, done=None):
        try:
            results[name] = create(officer).beneficiary_reference
        except Exception as exc:  # noqa: BLE001 - asserted below
            errors.append(exc)
        finally:
            connection.close()
            if done:
                done.set()

    thread_a = threading.Thread(target=run, args=("A", officers[0]), name="A")
    thread_b = threading.Thread(target=run, args=("B", officers[1], b_done), name="B")
    thread_a.start()
    assert a_has_number.wait(timeout=10)
    thread_b.start()

    # While A holds ESS-000001 but has not saved, B must be blocked on the lock.
    assert not b_done.wait(timeout=1)

    release_a.set()
    thread_a.join(timeout=10)
    thread_b.join(timeout=10)

    assert errors == []
    assert results == {"A": "ESS-000001", "B": "ESS-000002"}
    assert OperationalRecord.objects.filter(country=country).count() == 2


def test_other_countries_are_not_blocked(essos_officers, monkeypatch):
    """The lock is per country: Westeros creates proceed while Essos holds its lock."""
    _, officers = essos_officers
    westeros = CountryFactory(code="WES", timezone="UTC")
    DistrictFactory(country=westeros, code="WIN")
    ProgramFactory(country=westeros, code="CASH")
    westeros_officer = UserFactory(country=westeros)
    essos_has_number, release_essos = threading.Event(), threading.Event()
    real_next_reference = services.next_reference

    def next_reference(country_):
        reference = real_next_reference(country_)
        if country_.code == "ESS":
            essos_has_number.set()
            release_essos.wait(timeout=10)
        return reference

    monkeypatch.setattr(services, "next_reference", next_reference)

    def essos_create():
        try:
            create(officers[0])
        finally:
            connection.close()

    essos_thread = threading.Thread(target=essos_create)
    essos_thread.start()
    assert essos_has_number.wait(timeout=10)
    try:
        record = services.create_record(
            user=westeros_officer,
            district_code="WIN",
            program_code="CASH",
            registration_date=datetime.date(2026, 1, 1),
        )
        assert record.beneficiary_reference == "WES-000001"  # not blocked by Essos
    finally:
        release_essos.set()
        essos_thread.join(timeout=10)


def test_burst_of_simultaneous_creates_gets_unique_references(essos_officers):
    """Ten people in the same country, district and program press save at once."""
    country, officers = essos_officers
    start_together = threading.Barrier(len(officers), timeout=10)

    def create_after_barrier(index):
        start_together.wait()
        return create(officers[index])

    results, errors = run_in_threads(create_after_barrier, len(officers))

    assert errors == []
    references = [r.beneficiary_reference for r in results]
    assert len(set(references)) == len(officers)
    assert sorted(references) == [f"ESS-{n:06d}" for n in range(1, len(officers) + 1)]
    assert OperationalRecord.objects.filter(country=country).count() == len(officers)
