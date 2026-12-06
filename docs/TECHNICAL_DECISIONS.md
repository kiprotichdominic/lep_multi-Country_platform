# Technical Decisions: LEP Multi-Country Platform

| | |
|---|---|
| **Status** | Final for the assessment submission. Reflects the code on `main`. |
| **Audience** | Engineers and technical reviewers |
| **Related** | [ARCHITECTURE.md](ARCHITECTURE.md) (diagrams, schema, security design) · [API.md](API.md) · [PLAN.md](PLAN.md) · [PRD.md](PRD.md) |
| **AI assistance** | Written with AI assistance (Claude), from the author's decisions and the implemented code. The author owns and maintains the content and can defend each decision. |

This document records the decisions that shaped the prototype. For each one it gives the alternatives considered and what the choice costs. Section 3 lists what was designed but **not** built. Section 4 answers the assessment's four reflection questions.

## 1. Changes to the starter application

The brief asks for architectural changes to the starter to be documented.

| Starter | Now | Why |
|---|---|---|
| One `core` app | `core` (web UI), `accounts`, `countries`, `records`, `dashboards`, `api` | Each app owns one part of the domain, and dependencies point one way only (ARCHITECTURE §4.1) |
| One `settings.py` | `ve_platform/settings/{base,dev,test,prod}.py` | Production settings refuse to start with unsafe defaults. Tests always run with test settings. |
| Default `auth.User` | Custom `accounts.User` with `role` and `country` | Roles and the country assignment belong on the user, and a custom user model must exist before the first migration |
| SQLite only | PostgreSQL through `DATABASE_URL`; SQLite remains the zero-setup fallback | The brief prefers Postgres, and composite foreign keys and real row locking need it |
| Hard-coded dashboard cards | Figures computed from `OperationalRecord` rows by `dashboards/services.py` | The brief's figures (120 / 85 / 95) are produced by `seed_demo`, never hard-coded |
| No API | DRF API under `/api/v1/` with JWT, OpenAPI and throttling | Requirement B |
| Placeholder pages | Server-rendered Bootstrap UI for dashboards, records, countries and users | Exercises the same services as the API, without adding a JS build step |
| No tooling | Docker / docker-compose, ruff, pre-commit, GitHub Actions CI on PostgreSQL 16 | Repeatable setup and checks on every PR |

## 2. Decisions

### D1. Multi-tenancy: one shared schema with a `country` foreign key

**Decision.** All countries share one database and one schema. Every row that belongs to a country carries a foreign key to `Country`.

**Alternatives.**
- *Schema per country* (django-tenants). Stronger separation, but the central dashboard needs cross-schema `UNION` queries, and every migration runs once per country.
- *Database per country.* The strongest isolation and allows in-country data, but every deployment and query multiplies.

**Why.** Central aggregation is a core requirement, and with a shared schema it is a single `GROUP BY`. A new country is a row, not a deployment. With three countries and modest volumes, the operational cost of the alternatives buys little.

**Trade-off.** Isolation is enforced by the application, not the database, so a bug in scoping code could leak data. D2 is the mitigation. Database-per-country is not discarded: it is the "cell" option for a country whose regulations require in-country hosting (Q1).

### D2. Isolation is enforced in one place, and fails closed

**Decision.** `TenantScopedQuerySet.for_user(user)` (`countries/tenancy.py`) is the only scoping logic. API viewsets get their querysets through `CountryScopedMixin`, and the web views and admin go through the same method.
- LEP Admin: every row. Country roles: their own country. **Anyone else** (anonymous, inactive, a country role without a country, an unknown role): **no rows**.
- Access follows `role`, never `is_superuser`.
- An object in another country returns **404, not 403**, so a user can't learn what exists elsewhere.

**Alternatives.** Filter in each view, or use a thread-local "current tenant" that a global manager applies automatically.

**Why.** Filters written in each view get forgotten. A thread-local tenant is implicit, harder to test, and fails *open* when it isn't set. An explicit `for_user()` is easy to see in code review, and one method can be tested against every role.

**Evidence.** `countries/tests/test_tenancy.py` runs every scoped model against every kind of user. Removing the country filter fails 34 tests, and making it fail open fails 17. The API tests repeat the matrix for each endpoint.

**Trade-off.** New code must remember to call `for_user()`. Postgres Row-Level Security would catch a mistake at the database level, but it was not built (§3).

### D3. The server decides a record's country

**Decision.** For country roles, `create_record()` takes the country from the user's account and ignores any `country` in the request. LEP Admins have no country, so they must name one.

**Why.** Trusting a country sent by the client is the classic way to write into another tenant. Doing this in the service covers the API, the web UI and the admin in one place.

### D4. Country customisation: predefined options first, code hooks second

**Decision.** There are three tiers, each used only when the one before is not enough:
1. **Reference data.** Each country's own `District` and `Program` rows.
2. **Configuration.** `CountryConfiguration` holds *choices among predefined options*: the workflow preset (`standard` or `with_review`), the reference prefix and digit count, and extra record fields picked from a catalogue, each optionally required. Any change bumps `version`, and each record stores the `rules_version` it was created under.
3. **Code.** A `ConfigWorkflow` subclass registered for a country code (`records/workflows.py`). It can add create checks, narrow transitions, or act after a status change.

**Alternatives.**
- *Free-form JSON rules.* This was in an early draft and was dropped: valid JSON can still be meaningless (a reference regex of `^.*$`), and admins would be writing code without review.
- *An app or fork per country.* Duplicate code, with fixes that drift apart.
- *`if country == ...` in shared code.* Grows into an unmaintainable tangle.

**Why.** Most differences between countries are data, so they need no deployment. Options that live in code go through review and tests. Truly different behaviour is isolated in one module per country, and shared code never branches on country names.

**Trade-off.** A country that needs an option nobody anticipated has to wait for a code change. That is deliberate: rules that decide what is valid beneficiary data should be reviewed.

### D5. Country-specific fields live in `extra_data` (JSON), validated against the configuration

**Decision.** The core fields (reference, district, program, status, date) are typed, indexed columns. Fields that only some countries collect go into `extra_data`, which the service validates against the country's selected catalogue fields (type, limits, required). People never type JSON: `records/extra_fields.py` turns each field into a typed form input.

**Alternatives.** A nullable column per possible field, or an entity–attribute–value table.

**Why.** Columns need a migration for every new field and leave most of them null. EAV makes every query a join and loses typing. JSONB keeps the core queryable and the edges flexible.

**Trade-off.** Filtering or reporting on extra fields is weaker than on columns. A field that becomes important everywhere should be promoted to a column.

### D6. One role and at most one country per user, enforced by the database

**Decision.** `User.role` is one of `LEP_ADMIN`, `COUNTRY_ADMIN` and `COUNTRY_OFFICER`. `User.country` is nullable. A `CheckConstraint` requires LEP Admins to have no country and country roles to have one.

**Alternative.** A `CountryMembership(user, country, role)` table.

**Why.** It matches the roles in the brief, and the rule holds even for writes that skip the application.

**Trade-off.** A person who works in two countries needs two accounts today. The migration path is the membership table, with `for_user()` filtering on the user's set of countries. It only touches one method.

### D7. Database integrity beyond the application

- **Composite foreign keys** `(district_id, country_id)` and `(program_id, country_id)` on PostgreSQL. The database rejects a record whose district belongs to another country, even if code bypasses `save()`. On SQLite the model's `save()` enforces the same rule.
- `UNIQUE(country_id, beneficiary_reference)`, `CHECK` constraints against blank values, and `on_delete=PROTECT` everywhere. Users are deactivated, never deleted, so authorship is never lost.
- **Two identifiers.** A `bigint` primary key for joins, and a UUID `public_id` in URLs, so records can't be enumerated or counted.
- **Status is a `varchar`,** because valid values differ by country. The workflow validates it.
- **No future registration dates is a service rule, not a database check.** "Today" depends on the country's timezone, and a check in UTC would reject valid same-day registrations east of UTC.

### D8. Concurrency: row locks for reference numbers and status changes

**Decision.** Generating the next beneficiary reference locks the **country row** (`SELECT … FOR UPDATE`), so simultaneous creates in one country take numbers in turn and other countries are not blocked. Status changes lock the record row and re-check the stored status.

**Alternatives.** A database sequence per country, or retrying on unique-constraint violations alone.

**Why.** Sequences per country need DDL for each new country. Retrying alone failed half of 10 simultaneous creates in testing. With the lock, 10 threads gave 10 unique references on PostgreSQL (`records/tests/test_concurrency.py`; these tests skip on SQLite). The unique constraint remains the backstop.

### D9. Indexes are led by country

Every common query filters by country first, so the composite indexes start with `country_id`: `(country, status)`, `(country, registration_date)`, `(country, program)`, `(country, district)`. The single-column `country_id` index is turned off because those cover it. Dashboards run one aggregate query per breakdown. ARCHITECTURE §6.3 lists each index and the query it serves.

### D10. API framework and shape

- **Django REST Framework** with django-filter and drf-spectacular. Permissions, throttling, pagination and OpenAPI come with it, and reviewers will know it.
- **JSON only.** No browsable HTML API and no router root that lists every endpoint.
- **One error envelope**, `{"error": {"code", "message", "details"}}`, from a custom exception handler. A 500 response is generic, and its details go only to the logs. Unknown `/api/` paths return the JSON envelope even in debug mode.
- **Records are never replaced or deleted through the API.** There is no `PUT` or `DELETE`. `PATCH` changes only the status, through the workflow.
- **Versioned under `/api/v1/`,** so a breaking change becomes `v2`, and the domain apps never import from `api`.
- **Page-number pagination** with a capped `page_size`. Filters by status, district, program, a date range, and (for LEP Admins) country.

### D11. Authentication: JWT for the API, sessions for the browser

**Decision.** simplejwt with 15-minute access tokens and 1-day refresh tokens that rotate, with used refresh tokens blacklisted. Session authentication stays for the web UI and Swagger.

**Alternatives.** DRF's built-in tokens (they never expire and there is one per user), or OAuth2/OIDC.

**Why.** Short-lived tokens limit the damage of a leak, and blacklisting makes logout real. JWTs also suit the service-to-service calls of the cell model (Q1). OIDC is the right answer once LEP has an identity provider, and simplejwt can be swapped out for it without touching permissions.

### D12. Rate limiting and abuse prevention inside the application

**Decision.** DRF throttles with counters in Redis: `anon` 20/min per IP, `user` 120/min per user, `record_create` 30/min per user, plus **two login limits shared by the API, the web login and the admin login**: 5/min per IP and 10/hour per username. Client IPs come from `REMOTE_ADDR` and a configured `NUM_PROXIES`, never from a client-supplied `X-Forwarded-For`.

**Alternative.** Limits only at nginx or a WAF.

**Why.** Limits in the application know who the user is and which action is being taken, and they can be tested (`api/tests/test_throttling.py`). A gateway limit is still recommended in production as the outer layer. Redis is required as soon as more than one process runs: with three gunicorn workers and in-memory counters, a request slipped past the limit.

### D13. Smaller security choices

- The Django admin admits only active LEP Admins, even if `is_staff` is set on a country user by mistake. Admin lists and dropdowns are scoped by `for_user()` as well.
- Swagger UI and the schema are LEP-Admin only outside development, because "Try it out" acts on live data.
- Serializers list their fields explicitly. Emails are shown only to administrators, and password hashes and internal IDs never leave the server.
- `prod.py` refuses to start without a real secret key, `DATABASE_URL` and `ALLOWED_HOSTS`, and turns on HSTS, secure cookies, `X_FRAME_OPTIONS=DENY` and the SSL redirect.
- CORS is closed by default and opened per origin.

### D14. One aggregation service for the web UI and the API

`dashboards/services.py` computes the consolidated and per-country statistics (totals, status breakdowns, a 30-day comparison and a 12-month trend). The HTML dashboard and `/api/v1/dashboard/` both call it, so the two can't disagree. The consolidated view groups by country in the database rather than looping over countries in Python.

### D15. Server-rendered UI, kept close to the starter

Django templates with Bootstrap 5, and no SPA or JS build step. The brief gives UI little weight. Keeping the UI server-rendered means it uses the same services and scoping as the API, with one auth model (sessions) and no second codebase.

### D16. Testing and workflow

- **pytest-django and factory_boy.** 640 tests, 97% branch coverage. CI runs them on **PostgreSQL 16**, so the Postgres-only constraints and concurrency tests run there.
- **Security tests come first:** the isolation matrix, role permissions, 401/403/404 behaviour, smuggling a country into a create, throttling, and constraint violations.
- **One feature branch per stage, merged by pull request** (PRs #1–#14). Conventional Commits are checked locally by pre-commit and in CI.

## 3. Designed but not built

Where the time ran out, the approach is documented instead of half-built.

| Item | Status | Proposed approach |
|---|---|---|
| Postgres Row-Level Security | **Not built** | Each request sets `app.country_id`. A policy `USING (country_id = current_setting('app.country_id')::bigint)` is added on tenant tables, and LEP Admin requests use a role that bypasses it. This puts a database-level backstop under D2. |
| Audit log | **Not built** | An `AuditLog(actor, country, action, record_public_id, changes, created_at)` table written by the record service in the same transaction. It is shown in the ER diagram as planned. |
| `CountryStatsSource` interface for remote countries | **Not built** | The dashboard service would read each country through an interface, with a local (database) implementation and a remote (API) one, so that moving a country into its own cell doesn't change dashboard code. Today the service queries the database directly. |
| Service-to-service authentication for cells | **Design only** | mTLS between central and the cell, plus a service-account JWT with a read-only scope that can only see aggregates |
| Structured logs with request IDs, readiness probe | **Not built** | Logging is plain text to stdout today, and `/health/` reports liveness only. Add a request-ID middleware, JSON logs, and a `/ready/` check that tests the database and Redis. |
| Users API beyond listing | **Out of scope for the API** | `/api/v1/users/` is read-only as the brief requires. Creating and editing users is available in the web UI to LEP and Country Admins. |

## 4. Reflection questions

### Q1. How would you deploy and maintain this application across Westeros, Essos and Ulthos?

**One codebase, one container image, and two ways to host a country.**

- **Default: shared central deployment.** Countries without data-residency rules run in the central deployment: web containers behind a load balancer, managed PostgreSQL and Redis. This is the cheapest option, and central aggregation is a local query.
- **When regulation requires it: a country "cell".** A country that must keep beneficiary data in-country runs **the same image** with its own database in its own jurisdiction, configured only by environment variables. The central platform pulls **aggregated statistics only** through `GET /api/v1/countries/{id}/dashboard/`, over mTLS with a read-only service token. Beneficiary-level data never leaves the country. Moving a country into a cell is a data migration plus the `CountryStatsSource` switch (§3), not a fork.
- **Infrastructure differences.** Because the image is the same everywhere, a cell can run wherever the country can host a container and PostgreSQL: a cloud region, a local data centre or a managed host. Connectivity problems affect only that country's tile on the central dashboard, which should show the time of its last successful pull rather than fail.

**Release and maintenance.**
- CI (already in place) runs lint, `makemigrations --check` and the full suite on PostgreSQL for each PR. A build is promoted dev → staging → central → each cell in turn, with a health check before the next one.
- Migrations run as a **separate release step** before new containers take traffic, never on start-up. Breaking schema changes use expand/contract (add, dual-write, backfill, switch reads, drop later), so central and cells can run adjacent versions during a rollout. ARCHITECTURE §6.5 has the details.
- Country differences are **data**, so most changes for one country need no deployment at all. Configuration changes are versioned, and every record stores the rules version it was created under.
- The API is versioned (`/api/v1/`), so central and cells can be upgraded at different times without breaking each other.
- **Operations:** centralised logs and error monitoring with personal data scrubbed, Redis required wherever more than one process runs, per-country backups that follow each country's retention rules, and secrets from the platform's secret store, never the image.

### Q2. How would you accommodate a country introducing a substantially different operational workflow?

Go up the tiers in D4 only as far as needed:

1. **Can it be expressed with existing options?** For example, an extra review step is already the `with_review` preset, and extra data is catalogue fields. Then it is a configuration change, with no deployment.
2. **Is it a new, reusable shape of process?** Add a **new preset** or catalogue field in code, with tests. Every country can then choose it.
3. **Is it genuinely specific to that country?** Register a workflow subclass for its code:
   ```python
   @register_workflow("ULT")
   class UlthosWorkflow(ConfigWorkflow):
       def validate_create(self, data, errors): ...  # extra checks on create
       def allowed_transitions(self, user, record): ...  # who may move what, where
       def on_transition(self, record, frm, to, user): ...  # e.g. call a national registry
   ```
   The record service already calls these hooks for every country, so shared code doesn't change and doesn't branch on country names. The change lives in one module, reviewed and tested on its own.
4. **Is it a different process with its own data and screens** (for example, cash transfers with payment batches)? That is a new domain module, used by the countries that run it, rather than more conditions inside records.

Existing records keep the `rules_version` they were created under, so a workflow change can be rolled out without rewriting history. Records whose status no longer exists in the new workflow are handled by an explicit data migration.

### Q3. What are the biggest architectural or technical risks in your implementation?

| Risk | Why it matters | Current mitigation | Next step |
|---|---|---|---|
| **Isolation depends on application code** | A future view that queries `.objects` directly would leak another country's data | One scoping method, fail-closed rules, 404s instead of 403s, isolation tests across every model and endpoint, and a scoped admin | Postgres RLS as a database backstop (§3), and a test or lint rule that flags unscoped queries in views |
| **No audit trail** | Beneficiary data changes can't be traced to a person after the fact. That is an accountability and compliance gap. | `created_by` and timestamps only | The `AuditLog` written in the same transaction (§3) |
| **The cell model is designed, not proven** | Remote aggregation, service authentication and partial outages are untested | The API contract it would use exists and is tested | Build `CountryStatsSource` with a remote implementation and test it against a second instance |
| **Rate limits need Redis** | With in-memory counters and several processes, the limits leak | Documented; `REDIS_URL` in docker-compose | Make `REDIS_URL` mandatory in `prod.py`, and add a gateway limit |
| **Live dashboard aggregation** | `GROUP BY` over all records on every request will get slow at large volumes | Country-led composite indexes | Cache the summaries or use a materialized view, then partition `operational_record` by country |
| **One country per user** | Regional staff need several accounts | Database constraint keeps the model consistent | A `CountryMembership` table (D6) |
| **Configuration options can grow without control** | Every customer request turning into an option makes the presets hard to reason about | Options live in code and are reviewed. Truly different behaviour goes into workflow classes. | Review new options against existing ones before adding them |
| **SQLite fallback hides Postgres-only behaviour** | Composite foreign keys and concurrency tests skip on SQLite | CI runs the full suite on PostgreSQL 16 | Use docker-compose Postgres for local development by default |

### Q4. If you had another week, what would you improve and why?

In priority order, highest risk first:

1. **Postgres Row-Level Security.** Isolation is the property that matters most, and RLS turns a missed filter from a data leak into an empty result. Built with a test that issues deliberately unscoped queries.
2. **The audit log.** It is required before real beneficiary data goes in, and it is cheap now while all writes go through one service.
3. **Prove the cell model.** Build `CountryStatsSource` with local and remote implementations, mTLS and service tokens, run Ulthos as a second instance in docker-compose, and show it on the central dashboard with a "last updated" indicator. This is the part of the architecture with the most design and the least evidence.
4. **Operations.** JSON logs with request IDs, a readiness check, error monitoring, and a deploy pipeline that promotes the image across environments and runs migrations as a release step.
5. **Dashboard performance.** Load-test with about a million records, then add cached summaries and decide on partitioning based on the measurements rather than guesses.
6. **Multi-country users and finer permissions.** A membership table, and role rules in `allowed_transitions` (for example, an officer can't verify their own records).
7. **Write APIs for administration.** User and country configuration management over the API with the same permission checks as the web UI, so that country systems can integrate without the browser.
