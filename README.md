# LEP Multi-Country Platform

A working prototype of a multi-country operations platform for Let's End Poverty (LEP), built on the Django starter for the Full-Stack Engineer assessment.

It shows:

- **Country-level separation.** Westeros, Essos and Ulthos share one platform. Country staff only ever see their own country's data. Another country's objects return 404.
- **A central LEP dashboard** with consolidated figures computed from the database, plus a dashboard per country.
- **Country-specific rules without duplicated code:** each country chooses its workflow, reference format and extra record fields from predefined options, and a workflow registry handles anything configuration can't express.
- **A versioned REST API** (`/api/v1/`) with JWT authentication, role and country permissions, filtering, pagination, rate limiting and OpenAPI docs.
- **Integrity in the database:** check constraints, composite foreign keys that stop cross-country references, and row locks for concurrent writes.

640 automated tests, 97% branch coverage. CI runs lint, a missing-migrations check and the full suite on PostgreSQL 16 for every pull request.

## Screenshots

Taken from the seeded demo data (`seed_demo`).

| LEP Administrator: consolidated dashboard | Essos Country Officer: same app, one country |
|---|---|
| [![Central dashboard showing 300 beneficiaries across Westeros, Essos and Ulthos](docs/screenshots/01-central-dashboard.png)](docs/screenshots/01-central-dashboard.png) | [![Essos dashboard showing only Essos's 85 beneficiaries](docs/screenshots/02-country-officer-dashboard.png)](docs/screenshots/02-country-officer-dashboard.png) |
| All three countries, totals computed from the records (120 + 85 + 95 = 300) | Only Essos is visible: no country switcher, no Countries or Users pages, and other countries' records return 404 |

| Country-specific rules (Ulthos) | REST API (Swagger UI) |
|---|---|
| [![Ulthos configuration: review-step workflow, ULT-000001 references, required household size](docs/screenshots/03-ulthos-configuration.png)](docs/screenshots/03-ulthos-configuration.png) | [![Swagger UI listing the v1 endpoints](docs/screenshots/04-api-docs.png)](docs/screenshots/04-api-docs.png) |
| Ulthos uses the "with review" workflow, its own reference format and an extra required field, all chosen from predefined options | The `/api/v1/` endpoints, documented with OpenAPI |

## Documentation

| Document | Contents |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Architecture diagrams, multi-tenancy and isolation, country customisation, **ER diagram, constraints and indexes (§6)**, security, deployment model |
| [docs/TECHNICAL_DECISIONS.md](docs/TECHNICAL_DECISIONS.md) | Decisions, alternatives and trade-offs, changes to the starter, what wasn't built, and **answers to the four reflection questions** |
| [docs/API.md](docs/API.md) | Endpoints, authentication, permission matrix, sample requests and responses, errors, rate limits, a security walkthrough |
| [docs/PRD.md](docs/PRD.md) | Requirements, roles and acceptance criteria |
| [docs/PLAN.md](docs/PLAN.md) | The development plan and stages followed in the commit history |
| [docs/WIREFRAMES.md](docs/WIREFRAMES.md) | Screens and flows for each role |

## Quick start

### Option A: local Python (SQLite, no other services)

Requires **Python 3.12+**.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements/dev.txt
python manage.py migrate
python manage.py seed_demo         # 3 countries, 7 users, 300 records
python manage.py runserver
```

Open http://127.0.0.1:8000/ and sign in with one of the [demo users](#demo-users).

`requirements.txt` still works as in the starter. It installs the runtime dependencies only, without the test tools.

### Option B: Docker (PostgreSQL 16 + Redis 7)

```bash
docker compose up --build
docker compose exec web python manage.py seed_demo
```

The app runs on http://localhost:8000/ and Postgres is published on host port `5433`. Migrations run when the `web` container starts. This is a development convenience: in production they are a separate release step (see [Deployment](#deployment-considerations)).

### Demo users

`seed_demo` creates these accounts. The password for all of them is **`lep-demo-2026`** (set another with `--password`). The command refuses to run when `DEBUG` is off unless you pass `--force`.

| Username | Role | Sees |
|---|---|---|
| `lep_admin` | LEP Administrator | Every country, the consolidated dashboard, the admin console |
| `westeros_admin`, `essos_admin`, `ulthos_admin` | Country Administrator | Their country's records and users |
| `westeros_officer`, `essos_officer`, `ulthos_officer` | Country Officer | Their country's records |

The records match the brief's illustrative figures (Westeros 120, Essos 85, Ulthos 95). They are created through the same record service as real data, so they pass each country's validation and workflow. The dashboards count them; no figure is hard-coded.

## Using the API

Swagger UI: http://127.0.0.1:8000/api/v1/docs/ (OpenAPI schema at `/api/v1/schema/`). In development the docs are open to everyone. In other environments only LEP Administrators can open them, because "Try it out" acts on live data.

```bash
# Get a token
curl -s -X POST http://127.0.0.1:8000/api/v1/auth/token/ \
  -H 'Content-Type: application/json' \
  -d '{"username": "essos_officer", "password": "lep-demo-2026"}'

# Use it
curl -s http://127.0.0.1:8000/api/v1/records/?status=enrolled \
  -H "Authorization: Bearer <access token>"
```

| Endpoint | Methods | Who |
|---|---|---|
| `/api/v1/auth/token/`, `…/refresh/`, `…/blacklist/` | POST | Anyone (rate limited) |
| `/api/v1/me/` | GET | Signed in |
| `/api/v1/countries/`, `/api/v1/countries/{id}/` | GET | Countries the user may see |
| `/api/v1/dashboard/` | GET | LEP Administrators |
| `/api/v1/countries/{id}/dashboard/` | GET | Anyone who may see that country |
| `/api/v1/records/` | GET, POST | Own country (LEP Admins: all, and must name the country on create) |
| `/api/v1/records/{id}/` | GET, PATCH (status only) | Own country |
| `/api/v1/users/` | GET | LEP Administrators (all), Country Administrators (own country) |

[docs/API.md §7](docs/API.md#7-security-walkthrough-demo-script) has an eight-step walkthrough that demonstrates authentication, authorization, isolation and rate limiting with the demo users.

## Running the tests

```bash
pytest                        # always uses ve_platform.settings.test
coverage run -m pytest && coverage report
ruff check . && ruff format --check .
python manage.py makemigrations --check --dry-run
```

On SQLite, 5 tests skip because they need PostgreSQL (composite foreign keys, concurrent writers). To run everything locally, start Postgres with `docker compose up db` and set `DATABASE_URL=postgres://lep:lep@localhost:5433/lep`. CI always runs on PostgreSQL.

## Environment variables

Every variable is optional in development. [`.env.example`](.env.example) lists them all with their defaults. Copy it to `.env` to override any of them.

| Variable | Default | Notes |
|---|---|---|
| `DJANGO_SETTINGS_MODULE` | `ve_platform.settings.dev` (manage.py), `.prod` (wsgi/asgi), `.test` (pytest) | Set in the shell, not in `.env` |
| `DJANGO_SECRET_KEY` | development key | **Required in prod.** The prod settings refuse to start with the development key. |
| `DJANGO_DEBUG` | `True` in dev | Always off in prod |
| `DJANGO_ALLOWED_HOSTS` | `127.0.0.1,localhost` | **Required in prod** |
| `DATABASE_URL` | unset → SQLite `db.sqlite3` | **Required in prod** (PostgreSQL) |
| `REDIS_URL` | unset → in-memory cache | **Needed whenever more than one process runs**, or rate limits are counted per process |
| `THROTTLE_ANON` / `THROTTLE_USER` | `20/min` / `120/min` | General API limits |
| `THROTTLE_AUTH` / `THROTTLE_AUTH_USERNAME` | `5/min` / `10/hour` | Login limits, per IP and per username, shared by the API, web and admin logins |
| `THROTTLE_RECORD_CREATE` | `30/min` | Record creation per user |
| `NUM_PROXIES` | `0` | Trusted reverse proxies in front of Django, used to find the client IP |
| `CORS_ALLOWED_ORIGINS` | empty (no cross-origin access) | Comma-separated |
| `JWT_ACCESS_MINUTES` / `JWT_REFRESH_DAYS` | `15` / `1` | Token lifetimes |
| `DJANGO_CSRF_TRUSTED_ORIGINS`, `DJANGO_SECURE_SSL_REDIRECT`, `DJANGO_SECURE_HSTS_SECONDS`, `DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS` | see `.env.example` | Production hardening |
| `LOG_LEVEL` | `INFO` | |

## Dependencies

Runtime dependencies are pinned in [`requirements/base.txt`](requirements/base.txt), and test and tooling dependencies in [`requirements/dev.txt`](requirements/dev.txt).

| Package | Used for |
|---|---|
| Django 5.2 (LTS) | Web framework (from the starter) |
| djangorestframework, djangorestframework-simplejwt | REST API, JWT authentication |
| django-filter, drf-spectacular | API filtering, OpenAPI schema and Swagger UI |
| django-cors-headers | CORS allow-list |
| psycopg 3, dj-database-url | PostgreSQL, database configured from `DATABASE_URL` |
| redis | Shared cache for rate-limit counters |
| gunicorn, whitenoise | Production app server and static files |
| python-dotenv | Loads `.env` in development |
| pytest, pytest-django, factory_boy, coverage, ruff, pre-commit | Tests, coverage, linting, commit-message checks |

## Project layout

```
ve_platform/   settings split into base / dev / test / prod, root URLs
accounts/      custom User (role + country), role helpers, LEP-only admin access
countries/     Country, CountryConfiguration, District, Program; tenancy (for_user), presets and rules
records/       OperationalRecord, record service (create, validate, change status), workflow registry
dashboards/    aggregation service shared by the web UI and the API
api/           DRF: v1 viewsets, serializers, permissions, throttles, error envelope
core/          server-rendered web UI, login, health check, seed_demo command
docs/          architecture, decisions, API, requirements, plan, wireframes
```

## Deployment considerations

The prototype is not production-ready, but it is built to be deployed as a container. [ARCHITECTURE §10](docs/ARCHITECTURE.md#10-deployment-architecture) and [TECHNICAL_DECISIONS Q1](docs/TECHNICAL_DECISIONS.md#q1-how-would-you-deploy-and-maintain-this-application-across-westeros-essos-and-ulthos) have the full picture.

- **Live demo.** Deployed to a Hetzner VPS at https://lep.kiprotichdominic.com (PostgreSQL 16 + Redis 7, deployed from `main` after CI passes). Setup and operations: [infra/hetzner/README.md](infra/hetzner/README.md).
- **Image.** The `Dockerfile` builds a non-root image that serves the app with gunicorn and WhiteNoise. Static files are collected at build time.
- **Settings.** Run with `DJANGO_SETTINGS_MODULE=ve_platform.settings.prod` and set at least `DJANGO_SECRET_KEY`, `DATABASE_URL` and `DJANGO_ALLOWED_HOSTS`. Startup fails if any of them is missing.
- **Services.** PostgreSQL, and Redis (`REDIS_URL`) as soon as there is more than one worker or instance.
- **Migrations** run as a release step (`python manage.py migrate`) before new instances take traffic, never on start-up. Breaking schema changes use expand/contract.
- **TLS** terminates at a reverse proxy or load balancer that sets `X-Forwarded-Proto`. Set `NUM_PROXIES` to match, and add a per-IP limit at the proxy as an outer layer.
- **Countries with data-residency rules** run the same image as their own instance ("cell") with an in-country database. The central platform reads only aggregated statistics from it through the API. This is designed but not built (see below).

## Known limitations

These were designed but not built in the time available. [TECHNICAL_DECISIONS §3](docs/TECHNICAL_DECISIONS.md#3-designed-but-not-built) gives the proposed approach for each.

- Postgres Row-Level Security as a database backstop to the application's country scoping
- An audit log of record changes
- The remote-country data source and service-to-service authentication for the cell model
- Structured JSON logs with request IDs, and a readiness check (only liveness at `/health/`)
- One country per user; regional staff would need a membership table

## Development workflow

Work was done in stages on feature branches and merged into `main` through pull requests (#1–#14), following [docs/PLAN.md](docs/PLAN.md). Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/). They are checked locally by a pre-commit `commit-msg` hook (`pre-commit install`) and in CI by `.github/workflows/commit-messages.yml`.

## AI assistance

The brief allows AI tools and asks for significant AI-assisted work to be flagged.

I used **Claude**, through Claude Code, as a pair-programming assistant for documentation, code and tests throughout this assessment:

- **Documentation.** All documents in `docs/` and this README were drafted with Claude from my requirements and decisions, then reviewed and edited by me. Each document says so in its header.
- **Architecture.** I made the architectural decisions, including shared-schema tenancy, one scoping method that fails closed, configuration by predefined options with a workflow registry, and the cell deployment model. Claude was used to research alternatives and challenge them.

I reviewed, ran and tested every change before committing it, and I can explain and defend any part of the implementation in the technical review.
