# System Architecture and Design: LEP Multi-Country Platform

| | |
|---|---|
| **Status** | Updated to match the implementation on `main`. Items that were designed but not built are marked **Not built**. |
| **Audience** | Engineers and technical reviewers |
| **Related** | [PRD.md](PRD.md) (requirements and data-flow diagrams) · [API.md](API.md) · [WIREFRAMES.md](WIREFRAMES.md) · [PLAN.md](PLAN.md) · [TECHNICAL_DECISIONS.md](TECHNICAL_DECISIONS.md) |
| **AI assistance** | First draft written with AI assistance (Claude), working from the author's requirements and design decisions. The author owns and maintains the content. |

## 1. Purpose and scope

This document describes how the LEP platform is built:

- the tech stack
- the components and their responsibilities
- the multi-tenancy model
- the database schema
- the security design
- how the platform is deployed and scaled

It covers the prototype as built. It also describes the target deployment model that the prototype is designed to grow into.

## 2. Architectural summary

- **A modular monolith.** One Django codebase is split into apps that each own one area of the domain. Business logic lives in a services layer that both the HTML views and the REST API call.
- **Multi-tenancy with a shared database and shared schema.** Every tenant-owned row has a foreign key to `Country`. Data is scoped by country in **one place**: `TenantScopedQuerySet.for_user(user)`.
- **Country differences come from configuration.** Each country's rules live in a JSON configuration that is validated against a schema. A small **workflow registry** lets a country supply code when configuration isn't enough.
- **A versioned REST API** (`/api/v1/`) serves both the central dashboard and the countries. It is the boundary that lets a country move into its own deployment later without changing its contract.
- **A deployment that can become a cell model.** The prototype runs as one central deployment. A country with data-residency requirements can run the same image as its own "cell", which the central platform reads through the API.

## 3. Tech stack

| Layer | Choice | Notes |
|---|---|---|
| Language / runtime | Python 3.12 | Django 5.2 supports 3.10–3.13 |
| Web framework | Django 5.2 (LTS) | Same as the starter |
| API | Django REST Framework 3.18 | Viewsets, permissions, throttling, pagination |
| API auth | djangorestframework-simplejwt 5.x | Access and refresh tokens, rotation, blacklist |
| Filtering | django-filter 26.x | Declarative filters per list endpoint |
| API docs | drf-spectacular 0.30 | OpenAPI 3 schema and Swagger UI |
| Database | PostgreSQL 16 (SQLite as a local fallback) | Selected with `DATABASE_URL` through dj-database-url, driver psycopg 3 |
| Cache / rate-limit store | Redis 7 through Django's built-in `RedisCache` | LocMem cache in dev and tests |
| UI | Django templates and Bootstrap 5.3.3 (CDN) | Same as the starter. No JS build step. |
| App server | Gunicorn, with WhiteNoise for static files | Production image |
| Testing | pytest, pytest-django, factory_boy, coverage | |
| Packaging / local env | Docker and docker-compose | Services: `web`, `db`, `redis` |

**Third-party integrations:** none in the prototype. The platform sends nothing to outside services. Planned integrations are listed in §12.

## 4. System context and components

```mermaid
flowchart LR
    subgraph Users
        HQ["LEP HQ staff"]
        CS["Country staff<br/>Westeros · Essos · Ulthos"]
        EXT["API clients /<br/>country systems"]
    end

    subgraph Platform["LEP Platform (Django)"]
        WEB["Web UI<br/>templates + Bootstrap"]
        API["REST API /api/v1<br/>DRF"]
        ADM["Django admin<br/>configuration"]
        SVC["Services layer"]
        WEB --> SVC
        API --> SVC
        ADM --> SVC
    end

    HQ --> WEB
    CS --> WEB
    EXT --> API
    HQ --> ADM

    SVC --> PG[("PostgreSQL")]
    API --> RD[("Redis<br/>throttle counters")]
```

### 4.1 Django apps and responsibilities

| App | Owns | Depends on |
|---|---|---|
| `core` | Base layout, health check, HTML dashboard and record views | `dashboards`, `records` |
| `accounts` | Custom `User`, `Role` enum, role and access helpers | `countries` |
| `countries` | `Country`, `CountryConfiguration`, `District`, `Program`, configuration schema validation | — |
| `records` | `OperationalRecord`, `TenantScopedQuerySet`, `RecordService`, workflow registry | `countries`, `accounts` |
| `dashboards` | Aggregation services (consolidated and per-country) | `records`, `countries` |
| `api` (`api/v1/`) | Serializers, viewsets, permissions, throttles, exception handler, URL routing | all of the above |

```mermaid
flowchart TD
    api --> dashboards
    api --> records
    api --> accounts
    api --> countries
    core --> dashboards
    core --> records
    dashboards --> records
    records --> accounts
    records --> countries
    accounts --> countries
```

**Dependency rule:** dependencies point downwards only. Domain apps never import from `api` or `core`. Adding API version `v2` therefore leaves the domain logic untouched.

### 4.2 Layering inside a request

| Layer | Responsibility | Must not |
|---|---|---|
| View / ViewSet | HTTP concerns: parse the request, call a service, pick the status code | Contain business rules or build unscoped querysets |
| Serializer / Form | Shape and type validation | Decide which country a record belongs to |
| Service | Business rules, configuration-driven validation, workflow, transactions | Know about HTTP |
| QuerySet / Manager | Country scoping (`for_user`), aggregations | Be bypassed by `.objects.all()` in views or the API. Nothing checks this automatically yet; a test or lint rule for it is future work (§12). |
| Model / DB | Integrity: foreign keys, unique constraints, check constraints | — |

The request lifecycle and the access-decision diagrams are in [PRD §7.1–7.4](PRD.md#7-data-flow-and-access-design).

## 5. Multi-tenancy design

### 5.1 Model chosen: a shared schema with a country foreign key

| Option | Isolation | Central aggregation | Ops cost | New-country cost | Verdict |
|---|---|---|---|---|---|
| **Shared schema + `country_id`** | Application-enforced, with optional Postgres RLS | One `GROUP BY` | Lowest: one database, one set of migrations | Insert rows | ✅ Chosen for the prototype |
| Schema per country (django-tenants) | Strong (separate search_path) | Cross-schema `UNION` | Migrations run N times | Create a schema and migrate it | Rejected: makes aggregation harder for little gain at this scale |
| Database per country | Strongest; data can live in-country | Federated over the API | Highest | A new deployment | Kept as the **cell** option for countries with residency rules (§10) |

### 5.2 How isolation is enforced (defence in depth)

1. **Query layer** (`countries/tenancy.py`). Every model holding country data uses `TenantScopedQuerySet`: `Country`, `CountryConfiguration`, `District`, `Program`, `OperationalRecord` and `User`. `Model.objects.for_user(user)` is the only scoping logic in the codebase:
   - **LEP Admin:** all rows.
   - **Country Admin or Officer:** rows of their own country only.
   - **Anyone else:** **nothing**. This covers anonymous or inactive users, a country role without a country, and an unknown role. A gap in the rules therefore never turns into access to every country.

   Further rules:
   - **Access depends on `role`, never on `is_superuser`.** Superuser is a Django admin capability.
   - **Scoping can't be undone by later filters.** It can be chained before or after other filters, and a filter applied afterwards (such as a client's `?country=ESS`) can only narrow the result.
   - **Shared helpers.** `can_access_country()` and `for_country()` support permission checks and LEP drill-downs.
   - **Every API viewset** gets its queryset from `CountryScopedMixin.get_queryset()`, and the web views call `for_user()` directly.
   - **The Django admin is an LEP-only console** (`core/admin_site.py`). Its site admits only active LEP Admins, so a Country Admin or Officer is refused **even if `is_staff` or `is_superuser` is ticked on their account by mistake**. Country users work through the API and web UI instead.
   - **The admin is scoped anyway.** As a backstop, every admin list, inline and foreign-key dropdown also goes through `for_user()` (`countries/admin_scoping.py`), so relaxing the gate later couldn't leak data. A test fails if any admin for a model holding country data isn't scoped.
2. **Write path** (`records/services.py`). **Every** create, edit and status change goes through `create_record()`, `update_record()` and `change_status()`, whether it comes from the admin, the API or the web UI:
   - **Country comes from the user.** For country roles, `country` is taken from the user's account, and any `country` in the request is **ignored**. LEP Admins must name one.
   - **Edits respect isolation.** Editing and status changes require `can_access_country()`.
   - **New records start at the workflow's initial status**, and `rules_version` records which configuration version was in force.
   - **A blank reference is generated:** the next free number in the country's current format.
     - **Simultaneous creates can't collide.** While a number is picked and saved, the **country's row is locked** (`SELECT … FOR UPDATE`), so creates in the same country take numbers one after another. Other countries aren't blocked.
     - **Proved with real threads on Postgres.** 10 simultaneous creates give 10 unique references, a second creator waits while the first holds a number, and other countries carry on. Without the lock, half of the 10 failed with only a retry to fall back on.
     - **The unique constraint is the backstop.** A hand-typed reference can land on the same number, so a duplicate-reference error (and only that error) is retried up to 5 times. A reference typed by hand is never renumbered silently; a duplicate is an error.
   - **Validation, against the country's rules, reporting every error at once:**
     - the reference matches the country's format, and the error shows an example such as `ESS-000001`
     - the reference is unique in the country
     - the district and programme exist **in that country**
     - the programme is active
     - the registration date isn't after **today in the country's own timezone**
     - extra fields match their type and limits, required ones are present, and fields the country didn't select are rejected
   - **Status changes lock the database row** (`select_for_update`) and check the workflow against the stored status, so two concurrent changes can't both pass.
3. **Relational integrity.** The service checks that the district and programme belong to the record's country. In Postgres, a composite foreign key on `(district_id, country_id)` → `District(id, country_id)` is created by a migration, so the database rejects a mismatch even if the code is wrong.
4. **No existence leaks.** Object lookups go through the scoped queryset, so an object in another country returns 404, not 403.
5. **Tests.**
   - `countries/tests/test_tenancy.py` runs every scoped model against every kind of user. The suite was **mutation-checked**: removing the country filter fails 34 tests, and failing open instead of closed fails 17.
   - The API tests repeat the same checks for every endpoint: lists contain only the user's country, and another country's objects return 404.
6. **Postgres Row-Level Security: not built.** The proposed design: each request sets `SET app.country_id = …`, a policy `USING (country_id = current_setting('app.country_id')::bigint)` enforces it, and LEP Admins use a bypass role. It is the first item in [TECHNICAL_DECISIONS §3](TECHNICAL_DECISIONS.md#3-designed-but-not-built).

### 5.3 Country customisation

Customisation has three tiers. Each tier is used only when the one before it is not enough.

| Tier | Mechanism | Example |
|---|---|---|
| 1. Reference data | Rows in `District` and `Program` | Essos runs "Livelihoods" and Westeros doesn't |
| 2. Configuration | `CountryConfiguration`: choices from predefined options only | Workflow preset, reference prefix and length, extra fields from a catalogue |
| 3. Code hook | A workflow class registered for the country code | A country that needs an external verification call before `enrolled` |

**How configuration works** (implemented in `countries/presets.py` and `countries/rules.py`):

Admins **choose from predefined options and never write rules by hand**. An earlier draft stored free-form JSON overrides. That was dropped, because JSON that is well-formed can still be meaningless, for example a pattern like `^.*$` that accepts any reference.

| Choice | Stored as | Options |
|---|---|---|
| Workflow | `workflow` | `standard`: registered → verified → enrolled → exited, with rejection possible at the first two stages. `with_review`: adds `pending_review` before verification. |
| Reference format | `reference_prefix` + `reference_digits` | The prefix defaults to the country code, and the digit count is 4–12. The regex is **generated**, so `ULT` with 6 digits gives `ULT-000001`. |
| Extra record fields | `extra_fields` + `required_fields` | Checkboxes from a fixed catalogue: household size, head of household, national ID, phone number, date of birth, village, disability. Each selected field can be marked required. |

- **A country with no configuration row** runs on the standard workflow, a `<CODE>-000000` reference and no extra fields.
- **Options live in code.** They're product decisions, so adding a workflow or a catalogue field goes through code review and tests. Choosing among them is configuration and needs no deployment.
- **Invalid choices never reach the database.** These are rejected when the configuration is saved, from the admin or from code:
  - an unknown workflow or field
  - a digit count out of range
  - a required field that isn't selected
- **A second check behind the first.** The assembled rules are also validated by `CountryRules.from_settings()`, which checks statuses, transitions and field specs. That also protects against a bug in a preset.
- **Any change to a choice bumps `version`**, so it's always possible to tell which rule set was in force.
- **Other code reads an immutable `CountryRules` object** returned by `country.get_rules()`.
- **Ulthos example:** workflow `with_review`, prefix `ULT`, 6 digits, extra field `household_size` (required). A country that needs something outside these options gets a new preset or catalogue entry, or, for truly different behaviour, a registered workflow class (tier 3).

Workflow registry (`records/workflows.py`). The service always asks `get_workflow(country)`. Every country gets `ConfigWorkflow`, driven by its configuration, unless a subclass is registered for its code with `@register_workflow("ULT")`. That subclass can add create checks, narrow the allowed transitions, or react after a status change, without any shared code branching on country names. `allowed_transitions(user, record)` is also where role rules ("who may verify") go.


```mermaid
flowchart LR
    S["RecordService"] --> R{"workflow_registry.get(country.code)"}
    R -- "registered override" --> C["e.g. UlthosWorkflow<br/>(subclass of ConfigWorkflow)"]
    R -- "none" --> D["ConfigWorkflow<br/>(driven purely by configuration)"]
    C --> H["Hooks: validate_create, allowed_transitions,<br/>on_transition"]
    D --> H
```

The registry supports a substantially different workflow for one country without branching shared code on country names. The override lives in one module that is registered under that country's code.

## 6. Database design

### 6.1 ER diagram

```mermaid
erDiagram
    COUNTRY ||--|| COUNTRY_CONFIGURATION : "configured by"
    COUNTRY ||--o{ DISTRICT : has
    COUNTRY ||--o{ PROGRAM : runs
    COUNTRY |o--o{ USER : "assigned to (country roles)"
    COUNTRY ||--o{ OPERATIONAL_RECORD : owns
    DISTRICT ||--o{ OPERATIONAL_RECORD : "located in"
    PROGRAM ||--o{ OPERATIONAL_RECORD : "enrolled in"
    USER ||--o{ OPERATIONAL_RECORD : creates
    USER ||--o{ AUDIT_LOG : performs
    OPERATIONAL_RECORD ||--o{ AUDIT_LOG : "changes recorded in"

    COUNTRY {
        bigint id PK
        varchar code UK "WES, ESS, ULT"
        varchar name UK
        boolean is_active
        varchar timezone
        char currency "ISO 4217"
        timestamptz created_at
        timestamptz updated_at
    }
    COUNTRY_CONFIGURATION {
        bigint id PK
        bigint country_id FK "unique"
        varchar workflow "preset key"
        varchar reference_prefix "blank = country code"
        smallint reference_digits "4-12"
        jsonb extra_fields "catalogue keys"
        jsonb required_fields "subset of extra_fields"
        int version
        timestamptz updated_at
    }
    DISTRICT {
        bigint id PK
        bigint country_id FK
        varchar code
        varchar name
    }
    PROGRAM {
        bigint id PK
        bigint country_id FK
        varchar code
        varchar name
        boolean is_active
    }
    USER {
        bigint id PK
        varchar username UK
        varchar email
        varchar role
        bigint country_id FK "nullable"
        boolean is_active
    }
    OPERATIONAL_RECORD {
        bigint id PK
        uuid public_id UK
        bigint country_id FK
        varchar beneficiary_reference
        bigint district_id FK
        bigint program_id FK
        varchar status
        date registration_date
        jsonb extra_data
        int rules_version "config version at creation"
        bigint created_by_id FK
        timestamptz created_at
        timestamptz updated_at
    }
    AUDIT_LOG {
        bigint id PK
        bigint actor_id FK
        bigint country_id FK
        varchar action
        uuid record_public_id
        jsonb changes
        timestamptz created_at
    }
```

`AUDIT_LOG` is **not built**. It is shown here as the proposed design; see [TECHNICAL_DECISIONS §3](TECHNICAL_DECISIONS.md#3-designed-but-not-built).

### 6.2 Constraints

| Table | Constraint | Purpose |
|---|---|---|
| country | `UNIQUE(code)`, `UNIQUE(name)` | Stable identifiers |
| country_configuration | `UNIQUE(country_id)` | Exactly one configuration per country |
| district / program | `UNIQUE(country_id, code)`, `UNIQUE(id, country_id)` | Codes are unique per country. The second constraint is the target of the composite foreign key. |
| user | `CHECK ((role = 'LEP_ADMIN' AND country_id IS NULL) OR (role <> 'LEP_ADMIN' AND country_id IS NOT NULL))` | The role/country rule is enforced in the database |
| operational_record | `UNIQUE(country_id, beneficiary_reference)` | No duplicate beneficiaries within a country |
| operational_record | Composite FK `(district_id, country_id)` → district, and `(program_id, country_id)` → program. `DEFERRABLE INITIALLY DEFERRED`. Postgres only, added by `records/migrations/0002`. | A district or programme from another country can never be stored, even by code that bypasses `save()`. On SQLite, `save()` enforces the same rule. |
| operational_record | `CHECK (beneficiary_reference <> '')`, `CHECK (status <> '')` | Required values can never be blank |
| operational_record | No future registration dates: **validated in the service, not the database** | "Today" depends on the country's timezone. Early morning in a UTC+3 country is still yesterday in UTC, so a UTC-based database check would reject valid same-day registrations. |
| All foreign keys from records and reference data | `on_delete=PROTECT` (country, district, programme, creator) | Nothing a record points at can be deleted. Users are deactivated instead, so authorship is never lost. |

### 6.3 Indexes

Every common query filters by country first, so composite indexes put `country_id` first. The automatic single-column index on `operational_record.country_id` is **turned off** (`db_index=False`), because every query it could serve is served by one of the composite indexes below. It would only slow down inserts.

| Index | Serves |
|---|---|
| `operational_record (country_id, status)` | Status breakdowns and the status filter |
| `operational_record (country_id, registration_date DESC)` | Date filters, "last 30 days", default ordering |
| `operational_record (country_id, program_id)` | Programme breakdown and filter |
| `operational_record (country_id, district_id)` | District breakdown and filter |
| `operational_record UNIQUE (country_id, beneficiary_reference)` | Also serves lookup and search by reference |
| `operational_record UNIQUE (public_id)` | Lookups through the API |
| `operational_record (district_id)`, `(program_id)` | Django's automatic foreign-key indexes. They're kept for the delete-protection checks, which look up a single district or programme. |
| `user (country_id, role)` | Users list scoped by country |

Dashboards use one `GROUP BY` aggregate query per breakdown, never a count per row in Python. At larger volumes, the consolidated dashboard can read from a materialized view or a cached summary table refreshed periodically.

### 6.4 Design decisions

- **Two record identifiers:** a `bigint` primary key for joins, and a UUID `public_id` in URLs so record IDs can't be enumerated or counted.
- **`extra_data` is JSONB:** country-specific fields don't need schema migrations. They are validated against the country's configuration, and the core fields stay in typed columns so they can be indexed and filtered.
  - **People never type the JSON.** `records/extra_fields.py` turns each field a country selected into a typed form input: a number with min and max, text with a maximum length, a Yes/No choice, a date picker, or a dropdown. Both the Django admin and the web UI's record form use it.
  - **The admin's add page starts by choosing the country.** That decides which districts, programmes and extra fields the form offers, and the country can't be changed on the form afterwards.
  - **The API keeps a JSON object.** `GET /countries/{id}/` describes the fields so clients know what to send.
- **Status is a `varchar`, not a database enum:** valid values differ by country, so the configuration and the service validate them.
- **One role per user, set on `User`:** this keeps the check constraint simple. Supporting users in several countries later means adding a `CountryMembership(user, country, role)` table (§12).

### 6.5 Migrations across environments

- Migrations are versioned in Git and generated with `makemigrations`. Review checks for missing migrations with `makemigrations --check`.
- **Expand/contract** for changes that would break running code:
  1. add new nullable columns or tables
  2. deploy code that writes to both old and new
  3. backfill with a data migration or management command
  4. switch reads over
  5. drop the old columns in a later release
- Migrations run as a separate release step (`python manage.py migrate`) before new app instances take traffic, never when the app starts.
- In the cell model, every country instance runs the **same image and the same migrations**. The release pipeline promotes a build through dev → staging → each country in turn.
- Postgres-only migrations (composite FKs, RLS) use `RunSQL` guarded by `connection.vendor == "postgresql"`, so the SQLite fallback keeps working.

## 7. Security architecture

| Concern | Design |
|---|---|
| Authentication | Browser: Django sessions, CSRF protection, `HttpOnly` cookies. API: JWT with a 15-minute access token and a 1-day refresh token that rotates and is blacklisted after use. |
| Authorization | Two layers:<br>1. **Role permission classes** (`api/v1/permissions.py`: `IsLEPAdmin`, `IsLEPAdminOrCountryAdmin`) decide whether a role may call an endpoint at all. If not, `403`.<br>2. **Country scoping** at the queryset level (§5.2) decides which rows are visible. Other countries' rows return `404`.<br><br>The Django admin only admits active LEP Admins, whatever the staff flags say. |
| Rate limiting | DRF throttles with counters in Redis (`api/throttling.py`): `anon` 20/min per IP, `user` 120/min per user, `record_create` 30/min per user. Over the limit returns 429 with `Retry-After`, and every refusal is logged. Verified with 3 gunicorn processes: with Redis the limit holds across processes, and without it a request slipped through (API.md §5). |
| Brute force | Two login limits, **per IP** (`auth`, 5/min) and **per username** (`auth_username`, 10/hour), shared by the API token endpoints, the web login and the admin login, so there's no unthrottled route. Client IP comes from `REMOTE_ADDR` plus a configured `NUM_PROXIES`, never a client-supplied `X-Forwarded-For`, which could otherwise reset the IP limit on every request. |
| Input validation | Serializer and form type checks, then service rules from configuration, then database constraints |
| Error handling | A custom DRF exception handler returns one error envelope. 500 responses are generic and the details only go to the logs. Custom 403, 404, 429 and 500 templates for HTML. |
| Data exposure | Serializers list their fields explicitly (never `__all__`). No password hashes and no internal record IDs are returned. Emails are only shown to admins. |
| Transport and headers (prod) | `SECURE_SSL_REDIRECT`, HSTS, `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE`, `X_FRAME_OPTIONS=DENY`, `SECURE_CONTENT_TYPE_NOSNIFF`, a strict `ALLOWED_HOSTS`, CORS limited to an allow-list |
| Secrets | Environment variables only. In production `DEBUG` defaults to off and the app refuses to start with the development secret key. |
| Service-to-service (cell model, **design only**) | mTLS between the central platform and a cell, plus a service account JWT with a read-only `lep_service` scope |

## 8. Configuration and environments

Settings are split into `ve_platform/settings/{base,dev,test,prod}.py`, chosen with `DJANGO_SETTINGS_MODULE`.

| Variable | Example | Purpose |
|---|---|---|
| `DJANGO_SETTINGS_MODULE` | `ve_platform.settings.dev` | Which environment's settings to load |
| `DJANGO_SECRET_KEY` | — | Required in prod |
| `DJANGO_DEBUG` | `False` | |
| `DJANGO_ALLOWED_HOSTS` | `lep.example.org` | |
| `DATABASE_URL` | `postgres://lep:lep@db:5432/lep` | Falls back to SQLite if unset |
| `REDIS_URL` | `redis://redis:6379/0` | Throttling and cache. Falls back to LocMem if unset. |
| `CORS_ALLOWED_ORIGINS` | `https://hq.lep.example.org` | |
| `JWT_ACCESS_MINUTES` / `JWT_REFRESH_DAYS` | `15` / `1` | Token lifetimes |
| `THROTTLE_ANON` / `THROTTLE_USER` | `20/min` / `120/min` | Rate limits, adjustable per environment |

## 9. Observability (prototype level)

- Plain-text logging to stdout (`LOG_LEVEL`). Request bodies and tokens are never logged. JSON logs with a request ID on each line are **not built** yet.
- `GET /health/` reports liveness. A readiness check that also tests the database and Redis is **not built**.
- Throttling and authentication failures are logged at `WARNING` so abuse can be spotted.

## 10. Deployment architecture

### 10.1 Prototype

```mermaid
flowchart LR
    U["Users"] --> NG["Reverse proxy / TLS<br/>(nginx or cloud LB)"]
    NG --> W1["web: gunicorn + Django"]
    W1 --> DB[("PostgreSQL")]
    W1 --> RS[("Redis")]
    REL["Release step:<br/>migrate + collectstatic"] -.-> DB
```

Locally, `docker compose up` brings up `web`, `db` and `redis`, and `python manage.py seed_demo` loads the demo data.

### 10.2 Target: a hybrid cell model

```mermaid
flowchart TB
    subgraph Central["Central region"]
        HQ["LEP HQ"] --> CP["Central platform<br/>(same image)"]
        CP --> CDB[("Central DB<br/>countries without residency rules")]
    end
    subgraph UlthosCell["Ulthos cell (in-country)"]
        UU["Ulthos staff"] --> UC["Country instance<br/>(same image, COUNTRY_CODE=ULT)"]
        UC --> UDB[("Ulthos DB")]
    end
    CP -- "GET /api/v1/countries/{id}/dashboard/<br/>mTLS + service JWT<br/>aggregates only" --> UC
```

- **Default:** countries share the central deployment, which is cheapest to run.
- **When regulation requires it:** a country runs as its own cell with its own database in its own jurisdiction. The central platform only pulls **aggregated statistics** through the API, so beneficiary-level data never leaves the country.
- **One codebase and one image:** cells differ only by environment variables and data. Releases go through CI/CD to central first and then to each cell in turn, with health checks between them.
- **Not built:** the central dashboard would talk to a `CountryStatsSource` interface, with a local implementation that reads the database and a remote one that calls the API, so moving a country into a cell wouldn't change dashboard code. Today `dashboards/services.py` queries the database directly.

## 11. Scalability

| Dimension | Approach |
|---|---|
| More countries | Add data through admin or a seed command. No code or schema change. |
| More records | Composite indexes led by country. Later: partition `operational_record` by `country_id`, and use materialized views for dashboards. |
| More traffic | The web tier is stateless (sessions in the DB or cache, throttle counters in Redis), so it scales horizontally behind a load balancer. |
| Differing workflows | Configuration first, and the workflow registry for code-level overrides (§5.3) |
| Regulatory isolation | The cell model (§10.2) |

## 12. Risks and future work

| Item | Notes |
|---|---|
| Missed scoping in new code | Mitigated by the shared mixin and isolation tests. Next: RLS (not built) and a check that flags unscoped queries in views. |
| Configuration grows too complex | Schema validation. Behaviour that is truly different goes into a registered workflow class rather than more configuration keys. |
| Users who work in several countries | Introduce `CountryMembership` and change `for_user` to filter on the user's set of countries |
| SSO / identity provider | Swap simplejwt for OIDC (for example Keycloak or Azure AD) when LEP has an IdP |
| Error monitoring | Sentry or similar, with personal data scrubbed |
| Audit trail | Not built; proposed design in §6.1 |

Answers to the assessment's reflection questions are in [TECHNICAL_DECISIONS.md §4](TECHNICAL_DECISIONS.md#4-reflection-questions).
