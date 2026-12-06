# API Documentation: LEP Multi-Country Platform

| | |
|---|---|
| **Status** | Checked against the implementation on `main`: the status codes, error envelope and rate limiting were verified against a running server with the seeded demo data. The generated OpenAPI schema at `/api/v1/schema/` is the field-level reference. |
| **Base URL** | `http://localhost:8000/api/v1/` |
| **Format** | JSON (`Content-Type: application/json`). Dates are ISO 8601. Timestamps are UTC. |
| **Interactive docs** | Swagger UI at `/api/v1/docs/` · OpenAPI schema at `/api/v1/schema/`. Open in development; outside development, only LEP Administrators can open them (`Try it out` acts on live data). |
| **Related** | [ARCHITECTURE.md](ARCHITECTURE.md) · [PRD.md](PRD.md) |
| **AI assistance** | First draft written with AI assistance (Claude), working from the author's requirements and design decisions. The author owns and maintains the content. |

## 1. Conventions

- **Versioning.** The version is in the URL (`/api/v1/`). Changes that break clients go into `/api/v2/`, and v1 stays available during a deprecation window.
- **Identifiers.**
  - Countries use a numeric `id`, as the brief specifies. They also have a stable `code` (`WES`, `ESS`, `ULT`).
  - Records are addressed by a UUID `id` (the `public_id`), so they can't be enumerated.
  - Districts and programmes are referenced by `code` inside their country, which is easier to read and can't point at another country's data.
- **Trailing slashes** are required.
- **Methods.** Only the methods listed for each endpoint are allowed. Any other method returns `405`.

## 2. Authentication

The API uses JWT bearer tokens. The browser UI uses Django session cookies, and the API also accepts them, so Swagger UI works after you log in.

### 2.1 Get a token: `POST /api/v1/auth/token/`

Rate limit: the `auth` scope, 5 requests per minute per IP.

```bash
curl -X POST http://localhost:8000/api/v1/auth/token/ \
  -H "Content-Type: application/json" \
  -d '{"username": "essos_officer", "password": "<password>"}'
```

`200 OK`
```json
{
  "access": "eyJhbGciOiJIUzI1NiIs...",
  "refresh": "eyJhbGciOiJIUzI1NiIs..."
}
```

`401 Unauthorized` (wrong credentials, with the same message whether the username or the password is wrong)
```json
{
  "error": {
    "code": "authentication_failed",
    "message": "No active account found with the given credentials.",
    "details": null
  }
}
```

### 2.2 Refresh: `POST /api/v1/auth/token/refresh/`

```bash
curl -X POST http://localhost:8000/api/v1/auth/token/refresh/ \
  -H "Content-Type: application/json" \
  -d '{"refresh": "<refresh token>"}'
```

`200 OK` returns a new `access` token and a new `refresh` token. The old refresh token is blacklisted (rotation).

### 2.3 Using the token

```bash
export TOKEN="<access token>"
curl http://localhost:8000/api/v1/countries/ -H "Authorization: Bearer $TOKEN"
```

| Token | Lifetime |
|---|---|
| Access | 15 minutes (`JWT_ACCESS_MINUTES`) |
| Refresh | 1 day, single use (rotated) (`JWT_REFRESH_DAYS`) |

Tokens carry only the user ID. Role, country and active status are read from the database on every request, so a role change or a deactivation takes effect immediately, without waiting for tokens to expire.

### 2.4 Log out: `POST /api/v1/auth/token/blacklist/`

```bash
curl -X POST http://localhost:8000/api/v1/auth/token/blacklist/ \
  -H "Content-Type: application/json" -d '{"refresh": "<refresh token>"}'
```

`200 OK`. The refresh token can no longer be used. The current access token expires on its own within 15 minutes.

### 2.5 Who am I: `GET /api/v1/me/`

```bash
curl http://localhost:8000/api/v1/me/ -H "Authorization: Bearer $TOKEN"
```

`200 OK`
```json
{
  "id": 5,
  "username": "essos_officer",
  "first_name": "",
  "last_name": "",
  "email": "essos_officer@example.org",
  "role": "COUNTRY_OFFICER",
  "role_display": "Country Officer",
  "country": {"id": 2, "code": "ESS", "name": "Essos"}
}
```

`country` is `null` for LEP Admins. Password hashes, permissions and staff or superuser flags are never returned.

### 2.6 Request format and defaults

- **JSON only.** Requests must send `Content-Type: application/json`. Anything else returns `415 unsupported_media_type`. Responses are always JSON, and there's no browsable HTML API.
- **Authentication is required by default.** Every endpoint requires it unless it's explicitly public. Only the token endpoints are public.
- **Unknown API URLs** return `404 not_found` in the same JSON format, in every environment.

## 3. Authorization

Each user has one role. Country roles are tied to one country.

| Endpoint | LEP Admin | Country Admin | Country Officer |
|---|---|---|---|
| `GET /countries/` | all | own | own |
| `GET /countries/{id}/` | any | own, else 404 | own, else 404 |
| `GET /dashboard/` | ✅ | 403 | 403 |
| `GET /countries/{id}/dashboard/` | any | own, else 404 | own, else 404 |
| `GET /records/` | all | own country | own country |
| `POST /records/` | any country (`country` required) | own (`country` ignored) | own (`country` ignored) |
| `GET /records/{id}/` | any | own, else 404 | own, else 404 |
| `PATCH /records/{id}/` | any | own, else 404 | own, else 404 |
| `GET /users/` | all | own country | 403 |

**Why 404 rather than 403 for another country's objects:** objects are looked up inside the caller's country-scoped queryset. To the caller, a record in another country is indistinguishable from one that doesn't exist, so the API doesn't reveal which beneficiaries are registered elsewhere. A **403** is only returned when the role itself can never use the endpoint.

## 4. Response formats

### 4.1 Paginated list

Every list endpoint uses page-number pagination. Default `page_size=25`, maximum `100`. Larger values are capped at 100.

```json
{
  "count": 85,
  "next": "http://localhost:8000/api/v1/records/?page=2",
  "previous": null,
  "results": [ ... ]
}
```

### 4.2 Error envelope

Every error has the same shape:

```json
{
  "error": {
    "code": "validation_error",
    "message": "Invalid input.",
    "details": {
      "beneficiary_reference": ["Must match format ESS-000000."]
    }
  }
}
```

| HTTP | `code` | When |
|---|---|---|
| 400 | `validation_error` | Invalid body or query parameter. `details` lists the errors per field. |
| 400 | `parse_error` | The body isn't valid JSON |
| 400 | `invalid_transition` | A status change the country's workflow doesn't allow |
| 401 | `not_authenticated` | No credentials |
| 401 | `authentication_failed` / `token_not_valid` | Wrong credentials, or an expired or invalid token |
| 403 | `permission_denied` | The role may not use this endpoint |
| 404 | `not_found` | Doesn't exist, **or** belongs to another country |
| 405 | `method_not_allowed` | Method not supported |
| 415 | `unsupported_media_type` | The body isn't JSON |
| 429 | `throttled` | Rate limit exceeded. See `Retry-After`. |
| 500 | `server_error` | Unexpected error. The message is generic and the details only go to the server logs. |

No stack traces, SQL or internal IDs are ever returned, in any environment where `DEBUG=False`.

## 5. Rate limiting

Implemented with DRF throttles (`api/throttling.py`). Counters are kept in the cache, which is **Redis in production**, so every worker and container shares them.

| Scope | Applies to | Default | Keyed by | Setting |
|---|---|---|---|---|
| `anon` | Every unauthenticated API request | 20 / min | Client IP | `THROTTLE_ANON` |
| `user` | Every authenticated API request | 120 / min | User | `THROTTLE_USER` |
| `auth` | `POST /auth/token/`, `/refresh/`, `/blacklist/`, **the web login and the admin login** | 5 / min | Client IP | `THROTTLE_AUTH` |
| `auth_username` | Same login points | 10 / hour | **The username being tried** (case and spaces ignored) | `THROTTLE_AUTH_USERNAME` |
| `record_create` | `POST /records/` | 30 / min | User | `THROTTLE_RECORD_CREATE` |

**Why these choices:**
- **Two login limits.** Per IP stops one machine guessing passwords. Per username stops a distributed attack on one account from many IPs. Once limited, even the correct password waits, so an attacker can't tell when they've found it.
- **One shared set of counters for every login route.** The API, the web login (`/accounts/login/`) and the admin login (`/admin/login/`) all count together, so there's no unthrottled side door.
- **Client IP comes from the real connection**, never a client-supplied `X-Forwarded-For` header. Otherwise anyone could fake a new IP on each request and never hit the limit. Behind a load balancer, set `NUM_PROXIES` to the number of trusted proxies.
- **Every refusal is logged at WARNING** (`Rate limit hit: scope=auth key=…`), so abuse is visible to operators.

When a limit is exceeded:

```
HTTP/1.1 429 Too Many Requests
Retry-After: 42
```
```json
{
  "error": {
    "code": "throttled",
    "message": "Request was throttled. Expected available in 42 seconds.",
    "details": {"retry_after": 42}
  }
}
```

The web and admin logins return a `429` page, *"Too many attempts"*, with the same `Retry-After` header.

**Verified with 3 server processes:** 8 bad logins in a row.
- **With Redis**, attempts 6–8 were refused, whichever process handled them.
- **Without Redis** (in-memory counters per process), the 8th attempt reached a process whose counter wasn't full and was **accepted for checking**.

That's why `REDIS_URL` is required wherever more than one process runs. In production, a gateway such as nginx `limit_req` or a cloud WAF should add an outer per-IP limit in front of Django.

**CORS:** cross-origin browser calls are **refused by default**. Origins that may call the API are listed in `CORS_ALLOWED_ORIGINS`. Same-origin use, such as Swagger and the web UI, needs no CORS.

## 6. Endpoints

### 6.1 `GET /api/v1/countries/`

Lists the countries the caller can access, sorted by name. **LEP Admins see every country, including inactive ones. Country users see only their own country.**

| Query param | Type | Description |
|---|---|---|
| `is_active` | `true` / `false` | Filter by active flag. Any other value returns `400 validation_error`; it's never silently ignored. |
| `search` | string | Name contains the term (case-insensitive), **or** code equals it (`ESS`) |
| `page`, `page_size` | int | Pagination (default 25, max 100) |

```bash
curl "http://localhost:8000/api/v1/countries/?search=ess" -H "Authorization: Bearer $TOKEN"
```

`200 OK` (LEP Admin, no filters)
```json
{
  "count": 3,
  "next": null,
  "previous": null,
  "results": [
    {"id": 2, "code": "ESS", "name": "Essos",    "is_active": true},
    {"id": 3, "code": "ULT", "name": "Ulthos",   "is_active": true},
    {"id": 1, "code": "WES", "name": "Westeros", "is_active": true}
  ]
}
```

An Essos user gets the same structure, with only Essos in `results`. Filters are applied **after** country scoping, so they can only narrow the result. An Essos user searching for `WES` gets an empty list.

### 6.2 `GET /api/v1/countries/{id}/`

Returns a country, plus **everything a client needs to create valid records there**: its workflow, reference format, statuses and allowed transitions, extra fields with their limits, districts and programmes.

```bash
curl http://localhost:8000/api/v1/countries/3/ -H "Authorization: Bearer $TOKEN"
```

`200 OK` (Ulthos, from the demo data)
```json
{
  "id": 3,
  "code": "ULT",
  "name": "Ulthos",
  "is_active": true,
  "timezone": "Asia/Jakarta",
  "currency": "ULD",
  "configuration": {
    "workflow": "with_review",
    "version": 1,
    "reference_pattern": "^ULT-\\d{6}$",
    "reference_example": "ULT-000001",
    "statuses": ["registered", "pending_review", "verified", "enrolled", "exited", "rejected"],
    "initial_status": "registered",
    "transitions": {
      "registered":     ["pending_review", "rejected"],
      "pending_review": ["verified", "rejected"],
      "verified":       ["enrolled", "rejected"],
      "enrolled":       ["exited"]
    },
    "extra_fields": {
      "household_size": {"type": "integer", "label": "Household size", "required": true, "min": 1, "max": 50},
      "village":        {"type": "string",  "label": "Village", "required": false, "max_length": 100}
    }
  },
  "districts": [
    {"code": "EAS", "name": "Eastern Shore"},
    {"code": "FOR", "name": "Great Forest"},
    {"code": "NOR", "name": "Northern Reach"}
  ],
  "programs": [
    {"code": "CASH", "name": "Cash Transfers",  "is_active": true},
    {"code": "HLTH", "name": "Health Outreach", "is_active": true}
  ]
}
```

- **Defaults:** a country with no configuration returns the defaults: `standard` workflow, version 1, `<CODE>-000000` references and no extra fields.
- **Inactive programmes** are listed with `"is_active": false`. They keep their records but accept no new ones.
- **Another country's ID returns `404 not_found`**, identical to an ID that doesn't exist, so callers can't probe for other countries. A non-numeric ID (`/countries/ESS/`) is also 404.
- **Read-only:** `POST`, `PUT`, `PATCH` and `DELETE` return `405`. Countries are managed in the admin console.

### 6.3 `GET /api/v1/dashboard/`

Consolidated statistics across all countries. **LEP Admins only.** Country Admins and Officers get `403`: *"Only LEP Administrators can access this."*

**Every figure is computed from the records when the request is made.** Nothing is stored or hardcoded, so a new record changes the totals on the next request. The response always takes **3 database queries**, however many records exist.

| Query param | Type | Description |
|---|---|---|
| `registered_from`, `registered_to` | date `YYYY-MM-DD` | Optional inclusive window, applied to every figure. An invalid date, a reversed window, or any other parameter returns `400`. |

```bash
curl http://localhost:8000/api/v1/dashboard/ -H "Authorization: Bearer $TOKEN"
```

`200 OK` (the demo data from `seed_demo`)
```json
{
  "generated_at": "2026-12-06T07:42:10Z",
  "window": {"registered_from": null, "registered_to": null},
  "totals": {"countries": 3, "beneficiaries": 300, "active": 266,
             "registered_last_30_days": 30, "registered_previous_30_days": 25},
  "by_status": {
    "registered": 54, "pending_review": 10, "verified": 78,
    "enrolled": 124, "exited": 15, "rejected": 19
  },
  "trend": {
    "months": ["2026-01", "2026-02", "…", "2026-12"],
    "total":  [26, 21, "…", 7]
  },
  "countries": [
    {"id": 2, "code": "ESS", "name": "Essos", "is_active": true,
     "beneficiaries": 85, "active": 77, "registered_last_30_days": 9,
     "trend": [10, 7, "…", 2],
     "by_status": {"registered": 15, "verified": 19, "enrolled": 43, "exited": 3, "rejected": 5}},
    {"id": 3, "code": "ULT", "name": "Ulthos", "is_active": true,
     "beneficiaries": 95, "active": 85,
     "by_status": {"registered": 19, "pending_review": 10, "verified": 25, "enrolled": 31, "exited": 5, "rejected": 5}},
    {"id": 1, "code": "WES", "name": "Westeros", "is_active": true,
     "beneficiaries": 120, "active": 104,
     "by_status": {"registered": 20, "verified": 34, "enrolled": 50, "exited": 7, "rejected": 9}}
  ]
}
```

**What the figures mean:**
- **`beneficiaries`:** records registered, within the window if one is given.
- **`active`:** beneficiaries **not** in a final status of their country's workflow, i.e. a status with no next step, such as `exited` or `rejected`. It's derived from each workflow, not a hardcoded list.
- **`trend`:** registrations per calendar month for the **last 12 months**, oldest first and zero-filled. There's an overall `total` series and one series per country (`countries[].trend`).
- **`registered_last_30_days` / `registered_previous_30_days`:** the 30 days up to today and the 30 days before, for a period-on-period change. The HQ view uses UTC dates.
- **`by_status`:** every status in the relevant workflows, **with 0 when nothing has it**, so the shape is stable.
  - In the overall totals, statuses are merged in workflow order (`pending_review` sits between `registered` and `verified`).
  - Each country lists only its own workflow's statuses. Westeros has no `pending_review`.

### 6.4 `GET /api/v1/countries/{id}/dashboard/`

Operational statistics for one country. **Available to anyone who may see that country:** its own Country Admin and Officers, and LEP Admins. Another country's ID returns `404`, identical to a missing ID. The window parameters are the same as above. The response always takes **5 database queries**.

```bash
curl http://localhost:8000/api/v1/countries/2/dashboard/ -H "Authorization: Bearer $TOKEN"
```

`200 OK` (Essos, demo data)
```json
{
  "generated_at": "2026-12-06T07:42:10Z",
  "window": {"registered_from": null, "registered_to": null},
  "country": {"id": 2, "code": "ESS", "name": "Essos"},
  "beneficiaries": 85,
  "active": 77,
  "registered_last_30_days": 4,
  "registered_previous_30_days": 6,
  "by_status": {"registered": 15, "verified": 19, "enrolled": 43, "exited": 3, "rejected": 5},
  "trend": {"months": ["2026-01", "…", "2026-12"], "counts": [10, "…", 2]},
  "by_program": [
    {"code": "LIVE", "name": "Livelihoods",    "count": 32},
    {"code": "FEED", "name": "School Feeding", "count": 32},
    {"code": "CASH", "name": "Cash Transfers", "count": 21}
  ],
  "by_district": [
    {"code": "BRA", "name": "Braavos",  "count": 31},
    {"code": "MEE", "name": "Meereen",  "count": 27},
    {"code": "VOL", "name": "Volantis", "count": 27}
  ]
}
```

- **`by_program` and `by_district` list every programme and district, including those with 0 records**, sorted by count, then by name.
- **`registered_last_30_days`** counts back from **today in the country's own timezone**.
- **The central platform would call this endpoint on a country instance** in the per-country deployment model (ARCHITECTURE §10.2). It returns aggregates only, never beneficiary-level data.

### 6.5 `GET /api/v1/records/`

Lists operational records. **LEP Admins see every country's records. Country users see only their own country's.** Default order is newest registration first.

| Query param | Type | Description |
|---|---|---|
| `status` | string | Exact match, e.g. `verified` |
| `program` | string | Programme code, e.g. `FEED` |
| `district` | string | District code, e.g. `MEE` |
| `registered_from`, `registered_to` | date `YYYY-MM-DD` | Inclusive date range |
| `country` | string | Country code. Useful for LEP Admins. For country users it can only narrow: `?country=WES` from an Essos user returns an empty list. |
| `search` | string | Reference **starts with** the term (case-insensitive), e.g. `ESS-0001` |
| `ordering` | string | `registration_date`, `beneficiary_reference`, `status` or `created_at`. Prefix `-` for descending. |
| `page`, `page_size` | int | Pagination (default 25, max 100) |

Invalid values (a date that isn't a date, an unknown `ordering`) return `400 validation_error` naming the parameter. They're never silently ignored.

```bash
curl "http://localhost:8000/api/v1/records/?status=verified&program=FEED&page_size=2" \
  -H "Authorization: Bearer $TOKEN"
```

`200 OK`
```json
{
  "count": 12,
  "next": "http://localhost:8000/api/v1/records/?page=2&page_size=2&program=FEED&status=verified",
  "previous": null,
  "results": [
    {
      "id": "7b0e4a52-3c1f-4c6e-9a43-0f2d1c6e8b11",
      "beneficiary_reference": "ESS-000084",
      "country": {"id": 2, "code": "ESS", "name": "Essos"},
      "district": {"code": "BRA", "name": "Braavos"},
      "program": {"code": "FEED", "name": "School Feeding"},
      "status": "verified",
      "registration_date": "2026-12-04",
      "extra_data": {},
      "rules_version": 1,
      "created_by": "essos_officer",
      "created_at": "2026-12-04T06:12:33Z",
      "updated_at": "2026-12-05T08:01:10Z"
    }
  ]
}
```

`id` is the record's public UUID. The internal database ID is never exposed. The list always takes **2 database queries**, however many rows a page holds.

### 6.6 `POST /api/v1/records/`

Creates a record through the record service, which applies the country's rules (ARCHITECTURE §5.2).

| Field | Type | Required | Rules |
|---|---|---|---|
| `district` | string | ✅ | District code **in the record's country** |
| `program` | string | ✅ | Code of an **active** programme in the record's country |
| `registration_date` | date | ✅ | Not after today **in the country's own timezone** |
| `beneficiary_reference` | string | optional | **Omit it, or send it blank, to get the next free number** (e.g. `ULT-000096`). If given, it must match the country's format and be unique in the country. |
| `extra_data` | object | depends | Only the country's selected extra fields, with their types and limits. Required ones must be present. |
| `country` | string | LEP Admin: ✅ | Country code (case-insensitive). **Ignored for country users**, who always create in their own country. |

- **The server sets** `status` (the workflow's initial status), `created_by` and `rules_version`.
- **Any other field returns `400`**, for example `"status": "enrolled"` gives `{"status": ["This field cannot be set here."]}`. It's never silently ignored.

```bash
curl -X POST http://localhost:8000/api/v1/records/ \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
        "district": "NOR",
        "program": "CASH",
        "registration_date": "2026-12-01",
        "extra_data": {"household_size": 5, "village": "Hilltop"}
      }'
```

`201 Created`, with a `Location: /api/v1/records/{id}/` header (Ulthos officer, demo data)
```json
{
  "id": "c2f9d8a1-6b47-4e0b-8d0f-5a9e3b7c1d24",
  "beneficiary_reference": "ULT-000096",
  "country": {"id": 3, "code": "ULT", "name": "Ulthos"},
  "district": {"code": "NOR", "name": "Northern Reach"},
  "program": {"code": "CASH", "name": "Cash Transfers"},
  "status": "registered",
  "registration_date": "2026-12-01",
  "extra_data": {"household_size": 5, "village": "Hilltop"},
  "rules_version": 1,
  "created_by": "ulthos_officer",
  "created_at": "2026-12-06T07:50:02Z",
  "updated_at": "2026-12-06T07:50:02Z",
  "allowed_transitions": ["pending_review", "rejected"]
}
```

`400 validation_error`. Every problem is reported at once, keyed by request field:
```json
{
  "error": {
    "code": "validation_error",
    "message": "Invalid input.",
    "details": {
      "district": ["Unknown district 'MEE' for Ulthos."],
      "registration_date": ["Registration date cannot be in the future."],
      "extra_data": ["household_size: this field is required."]
    }
  }
}
```

**Isolation example:** an Ulthos officer sends `"country": "WES"`. The field is ignored and the record is created in Ulthos, or rejected if the district doesn't exist there. It's never created in Westeros.

### 6.7 `GET /api/v1/records/{id}/` and `PATCH /api/v1/records/{id}/`

**`GET`** returns one record, plus **`allowed_transitions`**: the statuses the caller may move it to next. A UI can show exactly those buttons. Another country's record, a missing record and a malformed ID all return the same `404`.

**`PATCH`** changes the **status only**, and only to a status the country's workflow allows. The change runs under a row lock (ARCHITECTURE §5.2).

```bash
curl -X PATCH http://localhost:8000/api/v1/records/c2f9d8a1-6b47-4e0b-8d0f-5a9e3b7c1d24/ \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"status": "pending_review"}'
```

`200 OK` returns the updated record. In this example `status` is `pending_review` and `allowed_transitions` is `["verified", "rejected"]`.

`400 invalid_transition` (Ulthos can't skip its review step)
```json
{
  "error": {
    "code": "invalid_transition",
    "message": "Transition registered → verified is not allowed in Ulthos.",
    "details": {"from": "registered", "to": "verified", "allowed": ["pending_review", "rejected"]}
  }
}
```

- **Only `status` can be sent.** Any other field, or an empty body, returns `400 validation_error`.
- **Another country's record returns `404`**, and the status is unchanged.
- **`PUT` and `DELETE` return `405`.** Records are never replaced or deleted through the API, which keeps the history of every beneficiary.

### 6.8 `GET /api/v1/users/`

Lists user accounts, for administrators.

| Caller | Result |
|---|---|
| LEP Admin | Every account, in every country, including other LEP Admins |
| Country Admin | Accounts in **their own country** only. Never LEP Admins or other countries. |
| Country Officer | **`403 permission_denied`**: *"Only LEP Administrators and Country Administrators can access this."* |
| Not logged in | `401` |

Two checks apply, in order:
1. **Role** (`IsLEPAdminOrCountryAdmin`): may this kind of user call the endpoint at all? If not, `403`.
2. **Country scoping**: which rows they see.

Roles are read from the database on each request, so demoting a Country Admin to Officer blocks them on their very next call.

| Query param | Type | Description |
|---|---|---|
| `role` | `LEP_ADMIN` / `COUNTRY_ADMIN` / `COUNTRY_OFFICER` | Anything else returns `400` |
| `country` | string | Country code. Can only narrow. For a Country Admin, another country's code returns an empty list. |
| `is_active` | `true` / `false` | Strict. Anything else returns `400`. |
| `search` | string | Username, first name or last name **contains** the term (case-insensitive) |
| `ordering` | `username`, `last_name`, `date_joined` (prefix `-` for descending) | Default `username`. Anything else returns `400`. |
| `page`, `page_size` | int | Pagination (default 25, max 100) |

```bash
curl "http://localhost:8000/api/v1/users/?role=COUNTRY_OFFICER" -H "Authorization: Bearer $TOKEN"
```

`200 OK` (Essos Country Admin)
```json
{
  "count": 1,
  "next": null,
  "previous": null,
  "results": [
    {
      "id": 5,
      "username": "essos_officer",
      "first_name": "Missandei",
      "last_name": "",
      "email": "essos_officer@example.org",
      "role": "COUNTRY_OFFICER",
      "role_display": "Country Officer",
      "country": {"id": 2, "code": "ESS", "name": "Essos"},
      "is_active": true
    }
  ]
}
```

- **Fields never returned:** `password`, `is_superuser`, `is_staff`, `user_permissions`, `groups`, `last_login`, `date_joined`.
- **Read-only:** `POST`, `PUT`, `PATCH` and `DELETE` return `405`. Accounts are managed in the web UI (`/users/`) by LEP Admins and Country Admins.
- **The list always takes 2 database queries.**

### 6.9 `GET /health/`

Unauthenticated liveness check (from the starter): `200 {"status": "ok"}`.

## 7. Security walkthrough (demo script)

These steps use the seeded demo users and show authentication, authorization, isolation and rate limiting:

| # | Action | Expected |
|---|---|---|
| 1 | `GET /records/` without a token | `401 not_authenticated` |
| 2 | Log in as `essos_officer` and `GET /records/` | Only `ESS-*` records, `count` = 85 |
| 3 | As `essos_officer`, `GET /records/{westeros-record-id}/` | `404 not_found` |
| 4 | As `essos_officer`, `GET /dashboard/` | `403 permission_denied` |
| 5 | As `essos_officer`, `POST /records/` with `"country": "WES"` | Created in **Essos**, or 400. Never in Westeros. |
| 6 | As `essos_officer`, `GET /users/` | `403 permission_denied` |
| 7 | As `lep_admin`, `GET /dashboard/` | Totals 120 / 85 / 95 = 300 |
| 8 | Call `POST /auth/token/` with a wrong password 6 times within a minute | The 6th call returns `429 throttled` with `Retry-After` |

Each step is also covered by an automated test in the API test suite.
