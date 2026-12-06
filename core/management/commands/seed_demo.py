"""Load demo data: three countries, one user per role, and operational records.

    python manage.py seed_demo                 # top up to the demo counts
    python manage.py seed_demo --password X    # password for newly created users

Every record goes through the real record service: it is validated against its
country's rules, gets a generated reference, and reaches its status only via
transitions the workflow allows. The demo data therefore exercises the rules
instead of bypassing them. Dashboard figures are computed from these rows;
nothing is hard-coded.

Safe to run repeatedly: countries, configuration, districts, programs and users
are created if missing, and records are only added until each country reaches
its target count. Output is deterministic (fixed random seed).
"""

from __future__ import annotations

import datetime
import os
import random
from collections import deque

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.models import Role, User
from countries.models import Country, CountryConfiguration, District, Program
from records.models import OperationalRecord
from records.services import change_status, create_record, local_today

DEFAULT_PASSWORD = "lep-demo-2026"  # noqa: S105 - documented demo credential, dev only
RANDOM_SEED = 2026
HISTORY_DAYS = 365

#: Target status mix. Statuses a country's workflow lacks are skipped.
STATUS_WEIGHTS = {
    "registered": 20,
    "pending_review": 10,
    "verified": 25,
    "enrolled": 35,
    "exited": 5,
    "rejected": 5,
}

DEMO_COUNTRIES = [
    {
        "code": "WES",
        "name": "Westeros",
        "timezone": "Europe/London",
        "currency": "WSD",
        "records": 120,
        "configuration": {"workflow": "standard"},
        "districts": [("KGL", "King's Landing"), ("WIN", "Winterfell"), ("RVR", "Riverrun")],
        "programs": [("CASH", "Cash Transfers"), ("FEED", "School Feeding")],
    },
    {
        "code": "ESS",
        "name": "Essos",
        "timezone": "Africa/Nairobi",
        "currency": "ESD",
        "records": 85,
        "configuration": {
            "workflow": "standard",
            "extra_fields": ["phone_number"],
        },
        "districts": [("MEE", "Meereen"), ("BRA", "Braavos"), ("VOL", "Volantis")],
        "programs": [
            ("CASH", "Cash Transfers"),
            ("FEED", "School Feeding"),
            ("LIVE", "Livelihoods"),
        ],
    },
    {
        "code": "ULT",
        "name": "Ulthos",
        "timezone": "Asia/Jakarta",
        "currency": "ULD",
        "records": 95,
        "configuration": {
            "workflow": "with_review",
            "extra_fields": ["household_size", "village"],
            "required_fields": ["household_size"],
        },
        "districts": [("NOR", "Northern Reach"), ("EAS", "Eastern Shore"), ("FOR", "Great Forest")],
        "programs": [("CASH", "Cash Transfers"), ("HLTH", "Health Outreach")],
    },
]

VILLAGES = ["Riverside", "Hilltop", "Stonebridge", "Greenfield", "Lakeview"]


class Command(BaseCommand):
    help = "Create demo countries, users and operational records (idempotent)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--password",
            default=os.environ.get("DEMO_PASSWORD", DEFAULT_PASSWORD),
            help="Password for demo users created by this run (default: $DEMO_PASSWORD "
            f"or '{DEFAULT_PASSWORD}'). Existing users keep their password.",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Allow running when DEBUG is off. Never use on production data.",
        )

    def handle(self, *args, **options):
        if not settings.DEBUG and not options["force"]:
            raise CommandError(
                "Refusing to load demo data with DEBUG off (looks like a shared or "
                "production environment). Use --force if you are sure."
            )
        # Not security-relevant: only picks demo values, seeded for repeatable output.
        self.rng = random.Random(RANDOM_SEED)  # noqa: S311
        self.password = options["password"]

        with transaction.atomic():
            lep_admin = self.ensure_user(
                "lep_admin", Role.LEP_ADMIN, None, is_staff=True, is_superuser=True
            )
            summary = [self.seed_country(spec) for spec in DEMO_COUNTRIES]

        self.report(lep_admin, summary)

    # --- Countries ---------------------------------------------------------------

    def seed_country(self, spec: dict) -> dict:
        country, _ = Country.objects.get_or_create(
            code=spec["code"],
            defaults={
                "name": spec["name"],
                "timezone": spec["timezone"],
                "currency": spec["currency"],
            },
        )
        CountryConfiguration.objects.get_or_create(country=country, defaults=spec["configuration"])
        for code, name in spec["districts"]:
            District.objects.get_or_create(country=country, code=code, defaults={"name": name})
        for code, name in spec["programs"]:
            Program.objects.get_or_create(country=country, code=code, defaults={"name": name})

        slug = spec["name"].lower()
        admin = self.ensure_user(f"{slug}_admin", Role.COUNTRY_ADMIN, country)
        officer = self.ensure_user(f"{slug}_officer", Role.COUNTRY_OFFICER, country)

        existing = OperationalRecord.objects.filter(country=country).count()
        missing = max(spec["records"] - existing, 0)
        for _ in range(missing):
            self.create_demo_record(country, officer, admin)

        return {"country": country, "admin": admin, "officer": officer, "added": missing}

    def ensure_user(self, username, role, country, **flags) -> User:
        user, created = User.objects.get_or_create(
            username=username,
            defaults={
                "role": role,
                "country": country,
                "email": f"{username}@example.org",
                **flags,
            },
        )
        if created:
            user.set_password(self.password)
            user.save(update_fields=["password"])
        return user

    # --- Records -------------------------------------------------------------------

    def create_demo_record(self, country: Country, officer: User, admin: User) -> None:
        rng = self.rng
        today = local_today(country)
        record = create_record(
            user=officer,
            district_code=rng.choice(list(country.districts.values_list("code", flat=True))),
            program_code=rng.choice(
                list(country.programs.filter(is_active=True).values_list("code", flat=True))
            ),
            registration_date=today - datetime.timedelta(days=rng.randrange(HISTORY_DAYS)),
            extra_data=self.extra_data_for(country),
        )
        target = self.pick_status(country)
        for status in self.path_to(country, record.status, target):
            change_status(user=admin, record=record, new_status=status)

    def extra_data_for(self, country: Country) -> dict:
        rules = country.get_rules()
        data = {}
        if "household_size" in rules.extra_fields:
            data["household_size"] = self.rng.randint(1, 12)
        if "village" in rules.extra_fields:
            data["village"] = self.rng.choice(VILLAGES)
        if "phone_number" in rules.extra_fields and self.rng.random() < 0.7:
            data["phone_number"] = f"+254 7{self.rng.randrange(10**8):08d}"
        return data

    def pick_status(self, country: Country) -> str:
        statuses = [s for s in STATUS_WEIGHTS if s in country.get_rules().statuses]
        return self.rng.choices(statuses, weights=[STATUS_WEIGHTS[s] for s in statuses])[0]

    @staticmethod
    def path_to(country: Country, start: str, target: str) -> list[str]:
        """Shortest sequence of allowed transitions from ``start`` to ``target``."""
        rules = country.get_rules()
        queue, previous = deque([start]), {start: None}
        while queue:
            status = queue.popleft()
            if status == target:
                path = []
                while previous[status] is not None:
                    path.append(status)
                    status = previous[status]
                return path[::-1]
            for nxt in rules.allowed_transitions(status):
                if nxt not in previous:
                    previous[nxt] = status
                    queue.append(nxt)
        return []

    # --- Output --------------------------------------------------------------------

    def report(self, lep_admin: User, summary: list[dict]) -> None:
        self.stdout.write(self.style.SUCCESS("Demo data ready."))
        self.stdout.write("")
        self.stdout.write(f"{'Country':<10} {'Records':>8} {'Added':>6}  Workflow")
        for row in summary:
            country = row["country"]
            total = OperationalRecord.objects.filter(country=country).count()
            workflow = country.configuration.get_workflow_display()
            self.stdout.write(f"{country.name:<10} {total:>8} {row['added']:>6}  {workflow}")
        self.stdout.write("")
        self.stdout.write("Users (password applies to users created by this run):")
        self.stdout.write(f"  {lep_admin.username:<20} LEP Administrator (admin console)")
        for row in summary:
            for key in ("admin", "officer"):
                user = row[key]
                self.stdout.write(
                    f"  {user.username:<20} {user.get_role_display()}, {row['country'].name}"
                )
