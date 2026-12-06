# Product Requirements: LEP Multi-Country Platform

| | |
|---|---|
| **Status** | Draft v1 |
| **Date** | 2026-12-06 |
| **Scope** | Prototype (assessment submission). Not intended to be production-ready. |
| **Related** | [ARCHITECTURE.md](ARCHITECTURE.md) (system design) · [API.md](API.md) (API spec) · [WIREFRAMES.md](WIREFRAMES.md) (screens and flows) · [PLAN.md](PLAN.md) (implementation stages) |
| **AI assistance** | First draft written with AI assistance (Claude), working from the author's requirements and design decisions. The author owns and maintains the content. |

## 1. Problem

Let's End Poverty (LEP) runs programmes in Westeros, Essos and Ulthos, and each country runs its operations on its own. Headquarters has no single place to see how all three countries are doing. Countries also differ in their programmes, districts, record formats and approval steps.

LEP needs one platform that does three things:

1. Lets each country run its operations on its own, so that one country can never see another country's data.
2. Gives headquarters one consolidated view across all countries.
3. Supports each country's own rules without a separate codebase for each country, and adds new countries without engineering work.

## 2. Goals and non-goals

### Goals

- **G1:** Country-level operations for Westeros, Essos and Ulthos, with enforced data isolation between countries.
- **G2:** A central LEP dashboard with consolidated statistics that are computed from live data, not hardcoded.
- **G3:** Country-specific configuration (programmes, districts, statuses, workflow rules, reference formats) without duplicating code.
- **G4:** Secure, versioned REST APIs for communication between the central platform and the countries.
- **G5:** A new country can be onboarded by adding data and configuration only, with no code changes.

### Non-goals (for this prototype)

- Polished UI or design work. Bootstrap stays as it is.
- Beneficiary case management beyond the core operational record.
- Payments, messaging or notifications.
- Self-service user registration and password reset.
- Fully built per-country infrastructure (federated deployment). It is designed and documented but not built.
- Production readiness: high availability, backups, monitoring.

## 3. Users and roles

| Role | Who | Scope | Primary needs |
|---|---|---|---|
| **LEP Administrator** | Headquarters operations and leadership | All countries | See consolidated performance, compare countries, look at any country's records |
| **Country Administrator** | Country operations lead | One assigned country | Manage users and records in their country, and monitor their country's dashboard |
| **Country Officer** | Field and registration staff | One assigned country | Register beneficiaries, and view and update operational records in their country |

Each user is assigned exactly one role. Each country role is tied to exactly one country. LEP Administrators belong to no country.

## 4. User stories

### LEP Administrator
- **US-1:** As an LEP admin, I can see total beneficiaries across all countries, broken down by country and status, so I can monitor the whole organisation.
- **US-2:** As an LEP admin, I can open any country's dashboard and records so I can look into problems.
- **US-3:** As an LEP admin, I can list users across all countries, filtered by country and role.

### Country Administrator
- **US-4:** As a country admin, I can see my country's dashboard: totals, how records split by status, programme and district, and recent registrations.
- **US-5:** As a country admin, I can list the users in my country.
- **US-6:** As a country admin, I can create records and move them through my country's status workflow.

### Country Officer
- **US-7:** As a country officer, I can register a new beneficiary record for my country, and invalid data is rejected with clear messages.
- **US-8:** As a country officer, I can search and filter my country's records by status, programme, district and registration date.

### Cross-cutting
- **US-9:** As any country user, I can never see, infer the existence of, or create data in another country.
- **US-10:** As an API client, I can authenticate, receive predictable responses and errors, and be rate-limited fairly.

## 5. Functional requirements

Priority: **P0** = must have for submission. **P1** = should have. **P2** = nice to have or document only.

### 5.1 Countries and configuration
| ID | Requirement | Priority |
|---|---|---|
| FR-1 | The system stores countries with a unique code, name, active flag, timezone and currency. | P0 |
| FR-2 | Each country has a configuration covering its programmes, its districts, its allowed statuses and status transitions, and the format its beneficiary references must follow. | P0 |
| FR-3 | Configuration is validated against a schema before it is saved. | P1 |
| FR-4 | A country can override the default workflow through a registered workflow class keyed by country code, without changing the shared code. | P1 |
| FR-5 | A new country can be added through admin or seed data with no code change. | P0 |

### 5.2 Users and access
| ID | Requirement | Priority |
|---|---|---|
| FR-6 | Every user has one role: LEP Admin, Country Admin or Country Officer. | P0 |
| FR-7 | The database enforces that LEP Admins have no country and country roles have exactly one. | P0 |
| FR-8 | Access follows the permission matrix in §6. | P0 |

### 5.3 Operational records
| ID | Requirement | Priority |
|---|---|---|
| FR-9 | A record has a beneficiary reference, country, district, programme, status, registration date and creator, plus optional country-specific extra fields. | P0 |
| FR-10 | A beneficiary reference is unique within its country. | P0 |
| FR-11 | A record's district and programme must belong to the record's country. | P0 |
| FR-12 | A country user's records are always created in that user's own country, whatever the request sends. An LEP Admin must name a country explicitly. | P0 |
| FR-13 | Status changes must follow the country's allowed transitions. | P1 |
| FR-14 | Changes to records are written to an audit log. | P2 |

### 5.4 Dashboards
| ID | Requirement | Priority |
|---|---|---|
| FR-15 | The consolidated dashboard shows total beneficiaries, totals per country, and status breakdowns. It is only available to LEP Admins. | P0 |
| FR-16 | Each country dashboard shows totals and breakdowns by status, programme and district. | P0 |
| FR-17 | All dashboard figures are computed from stored records. | P0 |
| FR-18 | The HTML dashboard and the API return identical figures, because both use the same service. | P0 |

### 5.5 API
| ID | Requirement | Priority |
|---|---|---|
| FR-19 | Endpoints: `GET /api/v1/countries/`, `GET /api/v1/countries/{id}/`, `GET /api/v1/dashboard/`, `GET /api/v1/countries/{id}/dashboard/`, `GET/POST /api/v1/records/`, `GET /api/v1/users/`. | P0 |
| FR-20 | Token authentication: short-lived access tokens with rotating refresh tokens. The browser UI uses session authentication. | P0 |
| FR-21 | List endpoints are paginated with a maximum page size, and support filtering where it makes sense. | P0 |
| FR-22 | Every error uses one consistent shape and never exposes stack traces or internal details. | P0 |
| FR-23 | Rate limits apply per user and per anonymous client, with tighter limits on login and record creation. Requests over the limit get 429 with `Retry-After`. | P0 |
| FR-24 | The API has machine-readable OpenAPI docs with an interactive viewer. | P1 |
| FR-25 | `GET/PATCH /api/v1/records/{id}/` lets clients read a single record and change its status. | P1 |

### 5.6 Demo data
| ID | Requirement | Priority |
|---|---|---|
| FR-26 | One command seeds the three countries, their configurations, one user per role, and records matching the illustrative figures: Westeros 120, Essos 85, Ulthos 95. | P0 |

### 5.7 User interface

The UI is server-rendered Django templates with Bootstrap 5.3.3, as in the starter. There is no SPA and no JS build step. The screens and flows are in [WIREFRAMES.md](WIREFRAMES.md).

| ID | Requirement | Priority |
|---|---|---|
| FR-27 | A role-aware dashboard at `/`: consolidated for LEP Admins, and the user's own country for everyone else. | P0 |
| FR-28 | A records list with the same filters and pagination as the API, scoped to the user's country. | P0 |
| FR-29 | A record creation form whose district and programme options and extra fields come from the user's country configuration. | P1 |
| FR-30 | A record detail page that offers only the status transitions the country allows. | P1 |
| FR-31 | A users list, plus add, edit and deactivate pages, for LEP Admins (all accounts) and Country Admins (Country Admins and Officers in their own country). | P1 |
| FR-32 | Custom 403, 404 and 429 pages that never reveal internal details. | P1 |
| FR-33 | Country reference data and configuration managed through Django admin. | P0 |

## 6. Permission matrix

| Capability | LEP Admin | Country Admin | Country Officer |
|---|---|---|---|
| List / view countries | All | Own | Own |
| Consolidated dashboard | ✅ | ❌ 403 | ❌ 403 |
| Country dashboard | Any | Own | Own |
| List / view records | All | Own country | Own country |
| Create records | Any country (must specify) | Own country | Own country |
| Change record status | Any | Own country | Own country (P1: subject to workflow) |
| List users | All | Own country | ❌ 403 |

If a user asks for an object in another country, the API answers **404 Not Found**, not 403. That way the response doesn't reveal that the object exists.

## 7. Data flow and access design

The diagrams below show how requests, data and access decisions move through the platform. They describe what is intended. Implementation details may still change, and ARCHITECTURE.md will hold the final versions.

### 7.1 System overview

Every request passes through the same layers. Authentication confirms who the caller is. Throttling caps how often they can call. Permissions check the role. Country scoping limits which rows a query can reach. Only then does business logic run. The browser UI and the API share the services layer, so they can't drift apart.

```mermaid
flowchart LR
    subgraph Clients
        B["Browser UI<br/>(session auth)"]
        C["API clients<br/>(JWT bearer)"]
    end

    subgraph Django["Django application"]
        direction TB
        AUTH["Authentication<br/>Session / JWT"]
        THR["Throttling<br/>per user, anon, scoped"]
        PERM["Role permissions<br/>LEP / Country Admin / Officer"]
        SCOPE["Country scoping<br/>TenantScopedQuerySet.for_user"]
        SVC["Services<br/>records, workflows, dashboards"]
        CFG["Country configuration<br/>+ workflow registry"]
        AUTH --> THR --> PERM --> SCOPE --> SVC
        SVC --> CFG
    end

    B --> AUTH
    C --> AUTH
    THR <-->|"rate counters"| REDIS[("Redis")]
    SVC <-->|"scoped queries"| PG[("PostgreSQL<br/>shared schema,<br/>country FK on tenant rows")]
```

### 7.2 Access decision for a request

Every protected endpoint follows this decision path. The country check happens **inside the query** rather than after the row is loaded. A record from another country is therefore never fetched, and the response is 404, so the caller can't tell whether it exists.

```mermaid
flowchart TD
    R["Incoming request"] --> A{"Authenticated?"}
    A -- No --> E401["401 Unauthorized"]
    A -- Yes --> T{"Within rate limit?"}
    T -- No --> E429["429 Too Many Requests<br/>+ Retry-After"]
    T -- Yes --> P{"Role allowed<br/>for this endpoint?"}
    P -- No --> E403["403 Forbidden"]
    P -- Yes --> L{"Role = LEP Admin?"}
    L -- Yes --> QA["Queryset: all countries"]
    L -- No --> QC["Queryset: filter country = user.country"]
    QA --> O{"Object lookup?"}
    QC --> O
    O -- "No (list)" --> OK["200 OK<br/>paginated + filtered"]
    O -- Yes --> F{"Found in<br/>scoped queryset?"}
    F -- No --> E404["404 Not Found<br/>(no existence leak)"]
    F -- Yes --> OK2["200 OK"]
```

### 7.3 Read flow: a country officer fetches a record

```mermaid
sequenceDiagram
    autonumber
    actor U as Essos Officer
    participant API as DRF view
    participant TH as Throttle (Redis)
    participant Q as TenantScopedQuerySet
    participant DB as PostgreSQL

    U->>API: GET /api/v1/records/{public_id}/ with Bearer JWT
    API->>API: Validate JWT, load user (role, country=Essos)
    API->>TH: Check user rate
    TH-->>API: Allowed
    API->>Q: records.for_user(user)
    Q->>DB: SELECT ... WHERE country_id = Essos AND public_id = ...
    alt Record belongs to Essos
        DB-->>Q: 1 row
        Q-->>API: Record
        API-->>U: 200 OK + record JSON
    else Record belongs to Westeros
        DB-->>Q: 0 rows
        Q-->>API: DoesNotExist
        API-->>U: 404 Not Found (error envelope)
    end
```

### 7.4 Write flow: creating an operational record

The record's country is set **on the server, from the user's assignment**. Any `country` value a country user sends in the request body is ignored. The record is then checked against that country's configuration before it is saved. The database constraints are the final guarantee.

```mermaid
sequenceDiagram
    autonumber
    actor U as Country Officer
    participant API as RecordViewSet
    participant S as RecordService
    participant CFG as CountryConfiguration
    participant WF as Workflow registry
    participant DB as PostgreSQL

    U->>API: POST /api/v1/records/ {reference, district, program, ...}
    API->>API: Auth + scoped throttle (record_create)
    API->>S: create(user, payload)
    S->>S: country = user.country (body country ignored)
    S->>CFG: Load config for country
    CFG-->>S: reference regex, statuses, required extra fields
    S->>S: Validate reference format and extra_data
    S->>S: Check district and program belong to country
    S->>WF: Initial status for this country
    WF-->>S: e.g. "registered"
    S->>DB: INSERT record
    alt Valid and unique
        DB-->>S: Created
        S-->>API: Record
        API-->>U: 201 Created + record JSON
    else Validation fails
        S-->>API: ValidationError
        API-->>U: 400 Bad Request + field errors
    else Duplicate reference in country
        DB-->>S: Unique constraint violation
        S-->>API: Conflict
        API-->>U: 400 Bad Request (reference already exists)
    end
```

### 7.5 Dashboard aggregation flow

The consolidated and country dashboards both call one aggregation service. The service runs a single grouped query against the database, not one query per row. For LEP Admins it covers all countries. For country users the same query is scoped to their own country.

```mermaid
flowchart LR
    subgraph Entry["Entry points"]
        H["HTML dashboard<br/>/"]
        D1["GET /api/v1/dashboard/<br/>(LEP Admin only)"]
        D2["GET /api/v1/countries/{id}/dashboard/"]
    end

    H --> SVC
    D1 --> SVC
    D2 --> SVC

    SVC["dashboards.services<br/>get_consolidated_stats(user)<br/>get_country_stats(user, country)"]
    SVC --> SC["Scope by user<br/>for_user(user)"]
    SC --> AGG["Aggregate query<br/>GROUP BY country, status, program, district<br/>COUNT(*)"]
    AGG --> PG[("PostgreSQL<br/>indexes: (country, status),<br/>(country, program),<br/>(country, registration_date)")]
    PG --> OUT["Totals per country<br/>+ status / program / district breakdowns"]
```

### 7.6 Data model and ownership

Every table that holds country data has a foreign key to `COUNTRY`, and that foreign key is what isolation is built on. Users have a nullable country: it is empty for LEP Admins, and a database check constraint makes it required for country roles.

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

    COUNTRY {
        bigint id PK
        string code UK
        string name
        boolean is_active
        string timezone
        string currency
    }
    COUNTRY_CONFIGURATION {
        bigint id PK
        bigint country_id FK "unique"
        string workflow "predefined preset"
        string reference_prefix
        int reference_digits
        json extra_fields "keys from a fixed catalogue"
        json required_fields
        int version
    }
    DISTRICT {
        bigint id PK
        bigint country_id FK
        string code "unique per country"
        string name
    }
    PROGRAM {
        bigint id PK
        bigint country_id FK
        string code "unique per country"
        string name
        boolean is_active
    }
    USER {
        bigint id PK
        string username UK
        string role "LEP_ADMIN, COUNTRY_ADMIN, COUNTRY_OFFICER"
        bigint country_id FK "null only for LEP_ADMIN"
    }
    OPERATIONAL_RECORD {
        bigint id PK
        uuid public_id UK
        bigint country_id FK
        string beneficiary_reference "unique per country"
        bigint district_id FK
        bigint program_id FK
        string status
        date registration_date
        json extra_data
        bigint created_by_id FK
    }
```

### 7.7 Deployment models: current and future

The prototype runs as **one central deployment**. If a country requires its data to stay inside its borders, that country can run its own instance ("cell") built from the same image with its own database. The central dashboard then reads the cell's statistics through the same versioned API, using service credentials over mTLS. This is designed and documented only; it is not built in the prototype.

```mermaid
flowchart TB
    subgraph Now["Prototype: single deployment"]
        HQ1["LEP HQ users"] --> APP1["Django app"]
        CU1["Westeros / Essos / Ulthos users"] --> APP1
        APP1 --> DB1[("Shared PostgreSQL<br/>row-level country scoping")]
    end

    subgraph Future["Future: hybrid cell model"]
        HQ2["LEP HQ users"] --> CENTRAL["Central platform"]
        CENTRAL --> DBC[("Central DB<br/>Westeros + Essos")]
        CENTRAL -- "GET /api/v1/countries/{id}/dashboard/<br/>service token over mTLS" --> CELL["Ulthos cell<br/>same image, own config"]
        CELL --> DBU[("Ulthos DB<br/>stays in-country")]
        UU["Ulthos users"] --> CELL
    end
```

## 8. Non-functional requirements

| ID | Category | Requirement |
|---|---|---|
| NFR-1 | Security / isolation | All tenant data is scoped through one shared mechanism, and automated tests cover cross-country access. |
| NFR-2 | Security | Production settings: `DEBUG=False`, secrets from environment variables, HSTS, secure cookies, CORS limited to known origins. |
| NFR-3 | Security | API responses never include password hashes, internal sequential IDs or stack traces. |
| NFR-4 | Abuse prevention | Rate limits are enforced through a shared cache (Redis) so they hold across processes. |
| NFR-5 | Performance | Common queries (by country with status or date) use indexes. Dashboards use aggregate queries, not row-by-row counts in Python. |
| NFR-6 | Scalability | Adding a country requires no schema or code change. The architecture also allows a per-country deployment where data must stay in-country. |
| NFR-7 | Maintainability | Views stay thin and business logic lives in services. Country-specific behaviour is driven by configuration. |
| NFR-8 | Testability | Automated tests cover authentication, authorization, isolation, validation, rate limiting and dashboard figures. |
| NFR-9 | Operability | The app runs locally with `docker compose up`, with a SQLite fallback. Schema changes go through versioned migrations. |
| NFR-10 | Data integrity | Database constraints (uniqueness, role/country check, protected foreign keys) back up application validation. |

## 9. Success criteria (acceptance)

The prototype is accepted when:

1. A Westeros officer, an Essos officer and an LEP admin, each signed in, see exactly the data the permission matrix allows, in both the UI and the API.
2. The consolidated dashboard shows 300 beneficiaries (120 / 85 / 95) after seeding, all computed from the database.
3. Each of these attempts fails with the correct status code, and a test covers it:
   - accessing another country's record
   - creating a record in another country
   - a country user reading the consolidated dashboard
4. Going over a rate limit returns 429.
5. Every required document is present: ARCHITECTURE (with the ER diagram), TECHNICAL_DECISIONS, API, and README.
6. The Git history shows incremental, staged commits.

## 10. Assumptions

- Data volume per country is modest, in the thousands of records rather than millions, so one shared database is enough for the prototype.
- Each user works in only one country. Users who work across several countries are a future extension.
- Each country can be described by configuration (programmes, districts, statuses, reference format) for now. Workflows that differ a lot are handled by the workflow registry.
- English only. No localisation required.

## 11. Risks

| Risk | Impact | Mitigation |
|---|---|---|
| Application code forgets to filter by country | Data leaks across countries | One scoping mechanism, isolation tests, and Postgres Row-Level Security documented as defence in depth |
| A country's data-residency rules ban central storage | The single-deployment model is blocked | The documented per-country deployment model, with the central dashboard reading that country through the API |
| Too much logic piles up in configuration | Hard to validate and debug | Configuration is validated against a schema. Complex behaviour goes in registered workflow classes. |
| In-process rate limiting is used in production | Limits are bypassed across workers | Redis-backed cache in production, and gateway-level limits documented |
| The two-day time limit | Incomplete scope | P0/P1/P2 priorities. Anything P2 that isn't built gets documented. |

## 12. Future considerations (out of scope)

- Users who belong to several countries, through a membership table.
- Postgres Row-Level Security enforced alongside the application-level scoping.
- Per-country deployments with mTLS service-to-service auth, and federated aggregation at the centre.
- Audit log UI, data export, and a reporting warehouse for cross-country analytics.
- Localisation and timezone-aware reporting per country.
