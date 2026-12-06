# Development Plan: LEP Multi-Country Platform

This is the working plan for extending the Django starter into a multi-country prototype. It records the main decisions, the target structure, the work stages and the definition of done. TECHNICAL_DECISIONS.md will give the full reasoning for each decision once it is built.

## Starting point

The starter provides:

- Django 5.2 with SQLite
- the default `auth.User` model; no project migrations exist yet
- a single `core` app
- a placeholder dashboard with hardcoded figures
- a health endpoint and one test

No project migrations exist yet, so a custom User model can be added now without migration pain.

## 1. Key decisions

| Area | Decision | Main alternative considered | Rationale |
|---|---|---|---|
| Tenancy model | One shared database and schema. Every tenant-owned row has a `country` foreign key, and all scoping goes through one queryset layer. | One Postgres schema per country (django-tenants), or one database per country | Easiest to aggregate centrally. One set of migrations. New countries are added as data, not code. Isolation is enforced in one place and covered by tests. |
| Defence in depth | Postgres Row-Level Security: documented, and implemented if time allows | None | If application code forgets to filter, the database still blocks cross-country reads. |
| Deployment | One central deployment for the prototype. The docs propose a per-country "cell" model: a country with data-residency rules runs its own instance of the same image, and the central dashboard reads it through the API. | Always one central deployment | Answers the regulatory and infrastructure question without building federation now. |
| Country customisation | Configuration first: each country gets a JSON config checked against a schema. A small workflow registry, keyed by country code, holds code-level overrides when config can't express a rule. | Separate apps or forks per country | Avoids duplicate code. A country only needs code when config can't express its rules. |
| Database | PostgreSQL via docker-compose, chosen through `DATABASE_URL`. SQLite stays as the quick local fallback. | SQLite only | The brief prefers Postgres, and RLS, JSONB and partial indexes need it. |
| API framework | Django REST Framework, django-filter, drf-spectacular | Plain Django views | Standard choice. Throttling, pagination, permissions and OpenAPI come with it. |
| API authentication | JWT via simplejwt (short-lived access tokens, rotating refresh tokens, blacklist), plus session auth for the browser UI | DRF tokens | Tokens expire, and they suit calls between central and country instances. Service-to-service mTLS or HMAC is documented for production. |
| User–country relationship | One country per user, stored on the User with a database CheckConstraint | A `CountryMembership` table | Simpler, and the database enforces it. Moving to a membership table later is documented. |
| Rate limiting | DRF throttles backed by Redis (LocMem cache in dev and tests): per user, per anonymous client, and scoped | Throttling at nginx or the gateway | Lives in the app and can be tested. Gateway limits are documented as the production layer. |
| Testing | pytest-django + factory_boy | Django `TestCase` only | Shorter fixtures, and test data can be built in layers. |

## 2. Application structure

```
ve_platform/          settings split: base / dev / prod / test
core/                 layout, health check, HTML dashboard (existing app, kept)
accounts/             custom User, roles, permission helpers
countries/            Country, CountryConfiguration, District, Program
records/              OperationalRecord, workflow registry, domain services
dashboards/           aggregation services shared by the HTML views and the API
api/v1/               serializers, viewsets, permissions, throttles, exception handler, urls
docs/                 PRD, PLAN, ARCHITECTURE (incl. DB schema), API, WIREFRAMES, TECHNICAL_DECISIONS
```

Guiding rule: views stay thin and services hold the logic. The HTML dashboard and `/api/v1/dashboard/` both call `get_consolidated_stats(user)`.

## 3. Data model

- **Country**
  - `code`: unique, for example `WES`, `ESS`, `ULT`
  - `name`, `is_active`, `timezone`, `currency`, timestamps
- **CountryConfiguration**: one per Country
  - `settings`: a JSONField checked against a schema. It holds allowed statuses and transitions, the beneficiary reference format (regex), extra required fields, and feature flags.
  - `version`, for auditing changes
- **District** and **Program**
  - foreign key to Country
  - `unique(country, code)`
- **User**: custom, based on AbstractUser
  - `role`: one of `LEP_ADMIN`, `COUNTRY_ADMIN`, `COUNTRY_OFFICER`
  - `country`: nullable foreign key
  - CheckConstraint: `LEP_ADMIN` has no country, and every country role must have one
- **OperationalRecord**
  - `public_id`: UUID shown in the API, so IDs can't be guessed in sequence
  - `country` (on_delete PROTECT), `beneficiary_reference`, `district`, `program`, `status`, `registration_date`
  - `extra_data`: JSON checked against the country config
  - `created_by`, timestamps
  - Constraint: `unique(country, beneficiary_reference)`
  - Validation: the district and program must belong to the same country as the record
  - Indexes: `(country, status)`, `(country, registration_date)`, `(country, program)`
- **AuditLog** (if time allows): who changed which record and when

Demo data comes from a `seed_demo` management command. It creates the 3 countries, their configs, one user for each role, and real records (Westeros 120, Essos 85, Ulthos 95). Dashboard figures are computed from these records, never hardcoded.

## 4. Data isolation and permissions

- **One scoping point.** `TenantScopedQuerySet.for_user(user)` is the only way to scope data. Every API viewset and HTML view gets its queryset through a shared `CountryScopedMixin`.
- **Country on create.** A new record's country comes from the user's assignment, never from the request body. LEP admins are the exception: they must name the country explicitly.
- **No existence leaks.** A request for an object in another country returns **404, not 403**, so users can't tell which objects exist elsewhere.

| Capability | LEP Admin | Country Admin | Country Officer |
|---|---|---|---|
| Countries: list and detail | all | own | own |
| Consolidated `/dashboard/` | ✅ | 403 | 403 |
| Country dashboard | any | own | own |
| Records: GET and POST | all / any country | own | own |
| Users | all | own country | 403 |

## 5. API design

| Endpoint | Methods |
|---|---|
| `/api/v1/auth/token/`, `/api/v1/auth/token/refresh/` | POST |
| `/api/v1/countries/`, `/api/v1/countries/{id}/` | GET |
| `/api/v1/dashboard/` | GET |
| `/api/v1/countries/{id}/dashboard/` | GET |
| `/api/v1/records/` | GET, POST |
| `/api/v1/records/{public_id}/` | GET, PATCH (status transitions, to show the workflow working) |
| `/api/v1/users/` | GET |
| `/api/v1/schema/`, `/api/v1/docs/` | GET (OpenAPI and Swagger UI) |

- **Pagination:** page-number based, with a capped `page_size`.
- **Filtering:**
  - by `status`, `program`, `district` and a `registration_date` range
  - by `country`, for LEP admins only
  - search on the beneficiary reference
- **Errors:** one envelope for every error, `{"error": {"code", "message", "details"}}`.
  - A custom exception handler makes sure stack traces never leak.
  - Serializers never return password hashes or internal IDs.
- **Throttling:**
  - defaults: anonymous 20/min, authenticated 120/min
  - scoped: login 5/min, record creation 30/min
  - over the limit returns 429 with `Retry-After`
- **Production hardening settings:** HSTS, secure cookies, `SECURE_*` settings, `DEBUG=False`, and CORS restricted to known origins.

## 6. Test plan

Security tests come first:

- **Isolation:**
  - an Essos officer gets 404 for a Westeros record
  - Essos users never see Westeros records in lists
  - a request can't create a record in another country by sending that country in the body
- **Roles:** country roles get 403 on the consolidated dashboard, and the users endpoint follows the permission matrix.
- **Authentication:** anonymous requests get 401, and expired or invalid tokens are rejected.
- **Validation:**
  - a duplicate reference is rejected
  - a district from another country is rejected
  - a reference that fails the country's regex is rejected
  - an illegal status transition is rejected
- **Throttling:** a 429 response, tested with lowered rates in test settings.
- **Dashboards:** totals match the database contents, and each country's data stays scoped to that country.
- **Database constraints:** the role/country CheckConstraint holds.

## 7. Git workflow and commit stages

Each stage gets its own feature branch, merged into `main` with clear, conventional commit messages.

Commit messages are checked against [Conventional Commits](https://www.conventionalcommits.org/) in two places:

- **Locally:** a `commit-msg` hook through pre-commit (`.pre-commit-config.yaml`). Run `pre-commit install` once per clone.
- **In CI:** `.github/workflows/commit-messages.yml` checks every new commit in a PR or a push to `main`, plus the PR title, because squash merges use it as the commit message. This check can't be skipped with `--no-verify`.
- **For any range of commits:** `scripts/check-commit-messages.sh origin/main..HEAD`.

1. `chore: add Postgres/docker-compose, DATABASE_URL, split settings`
2. `feat(accounts): custom User with roles and Country tenant model`. The User's country foreign key needs `Country`, and the custom user has to exist before any other migration, so the core `Country` model moved up into this stage.
3. `feat(countries): CountryConfiguration, District and Program models and admin`
4. `feat(records): OperationalRecord with constraints and indexes`
5. `feat(tenancy): country-scoped querysets and access helpers` + tests
6. `feat(records): config-driven validation and workflow registry` + tests
7. `chore: seed_demo management command`
8. `feat(api): DRF setup, JWT auth, exception handler, pagination`
9. `feat(api): countries endpoints`
10. `feat(api): records endpoints with filtering`
11. `feat(api): users endpoint`
12. `feat(api): consolidated and country dashboard endpoints`
13. `feat(api): throttling and abuse protection` + tests
14. `feat(web): dashboard driven by aggregation service`
15. `docs:` one commit each to finalise ARCHITECTURE and API against the code, plus TECHNICAL_DECISIONS and README

## 8. Documentation deliverables

- **ARCHITECTURE.md:** Mermaid diagrams for the prototype's single deployment and the proposed per-country cell deployment, the request flow, and how isolation works.
- **TECHNICAL_DECISIONS.md:** in ADR style. Covers each decision's alternatives and trade-offs, and answers the four reflection questions:
  - deployment and maintenance
  - a substantially different country workflow
  - biggest risks
  - what to improve with another week
- **API.md:** each endpoint with curl examples, authentication, the permission matrix, the error envelope and the rate limits.
- **Database schema:** the ER diagram, constraints, indexes and migration strategy live in [ARCHITECTURE.md §6](ARCHITECTURE.md#6-database-design) rather than a separate DATABASE.md.
- **WIREFRAMES.md:** screens, navigation by role, and user flows.
- **PRD.md:** problem, users, requirements, acceptance criteria.
- **README.md:** setup with Docker and local, dependencies, environment variables, demo users, how to run tests, deployment notes, and an "AI assistance" section stating where AI was used.

## 9. Timeline

- **Day 1:**
  - stages 1–7: foundation, models, isolation, seed data
  - stages 8–10: API core, countries and records endpoints
- **Day 2:**
  - stages 11–14: users and dashboard endpoints, throttling, HTML dashboard
  - full test pass
  - about 3 hours reserved for documentation

## 10. Definition of done

- `docker compose up` followed by `seed_demo` gives a working demo with one login for each role.
- All required endpoints work, and the security tests pass.
- Dashboard figures are computed from the database.
- All documents listed in section 8 are present and accurate.
- The commit history shows the stages above.
