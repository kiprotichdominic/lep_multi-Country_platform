# UI Wireframes and User Flows: LEP Multi-Country Platform

| | |
|---|---|
| **Status** | **Built** (stage 14). Differences from the original design are listed in §0. |
| **UI stack** | Server-rendered Django templates with Bootstrap 5.3.3 (as in the starter). No SPA and no JS build step. |
| **Related** | [PRD.md](PRD.md) · [ARCHITECTURE.md](ARCHITECTURE.md) · [API.md](API.md) |
| **AI assistance** | First draft written with AI assistance (Claude), working from the author's requirements and design decisions. The author owns and maintains the content. |

The UI is not graded heavily. It exists to show the backend behaviour working: role-aware dashboards, country isolation, validation driven by each country's configuration, and the status workflow. Every screen is backed by the same services and country scoping as the API.

## 0. As built (`core/views.py`, `core/templates/`)

| Screen | URL | Built on |
|---|---|---|
| S2 Consolidated dashboard | `/` (LEP Admin) | `dashboards.services.consolidated_stats`, the same figures as `GET /api/v1/dashboard/` |
| S3 Country dashboard | `/` (country users), `/countries/<id>/` | `country_stats`. Every count links to the filtered records list. |
| S4 Records list | `/records/` | `for_user()`, plus the **API's own `RecordFilter`**, so filters behave identically. Paginated at 25. |
| S5 New record | `/records/new/` | `records.services.create_record`. The country's extra fields are typed inputs (`records/extra_fields.py`). |
| S6 Record detail | `/records/<uuid>/` | `allowed_transitions_for` shows one button per allowed move, and `change_status` applies it |
| S7 Users | `/users/` | `User.objects.for_user()`. Country Officers get 403. |
| S8 Errors | — | `403.html`, `404.html`, `429.html` |

**Differences from the wireframes:**
- **LEP Admins pick the country on the new-record form itself.** The form's districts, programmes and extra fields depend on it, so changing it reloads the form for that country, keeping the reference and date already typed. It starts on the country they used last. Country users have no picker; the form is fixed to their own country.
- **Status changes are buttons for the allowed moves only**, rather than a dropdown.
- **The beneficiary reference is optional** and generated when left blank.
- **Users are added and edited in the app** (`/users/new/`, `/users/<id>/edit/`), with deactivate/reactivate on the user's page. Country Admins manage Country Admins and Officers of their own country only. Nobody changes their own role or country, deactivates themselves, or edits an account with more admin-console access than their own. Staff, superuser and group flags stay in the admin console.
- **Dashboards follow a card-based admin style**, with:
  - KPI cards with mini charts and a ↑/↓ % against the previous 30 days
  - a monthly registrations chart with 3 / 6 / 12-month ranges
  - a status bar chart and an active-share ring
  - a latest-registrations table
- **Charts use ApexCharts.** Their data is embedded in the page with `json_script` and computed by the same dashboard service as the API.
- **Brand palette:** teal `#0b7a6b`, forest `#123d2f`, lime `#8cc63f`, orange `#f0932b`, earth `#2e2419`, mint `#eef6ec`.

## 1. Screen inventory

| # | Screen | URL | LEP Admin | Country Admin | Country Officer |
|---|---|---|---|---|---|
| S1 | Login | `/accounts/login/` | ✅ | ✅ | ✅ |
| S2 | Consolidated dashboard | `/` | ✅ | — | — |
| S3 | Country dashboard | `/` (country users) or `/countries/<id>/` (LEP) | ✅ any | ✅ own | ✅ own |
| S4 | Records list | `/records/` | ✅ all | ✅ own | ✅ own |
| S5 | New record | `/records/new/` | ✅ picks country on the form | ✅ own (fixed) | ✅ own (fixed) |
| S6 | Record detail and status change | `/records/<public_id>/` | ✅ | ✅ | ✅ |
| S7 | Users list | `/users/` | ✅ all | ✅ own | — (hidden; 403 if opened directly) |
| S8 | Error pages | 403 / 404 / 429 | ✅ | ✅ | ✅ |
| — | Admin (Django admin) | `/admin/` | ✅ configuration | — | — |
| — | API docs (Swagger) | `/api/v1/docs/` | ✅ | — (hidden; 403 if opened directly) | — (hidden; 403 if opened directly) |

## 2. Navigation by role

```mermaid
flowchart LR
    L["S1 Login"] --> R{"Role?"}
    R -- "LEP Admin" --> D1["S2 Consolidated dashboard"]
    R -- "Country Admin" --> D2["S3 Country dashboard (own)"]
    R -- "Country Officer" --> D2

    D1 -- "click country card" --> D3["S3 Country dashboard (any)"]
    D1 --> RL["S4 Records list"]
    D2 --> RL
    D3 --> RL
    RL --> RN["S5 New record"]
    RL --> RD["S6 Record detail"]
    RN -- "201 saved" --> RD
    D1 --> UL["S7 Users list"]
    D2 -. "Country Admin only" .-> UL
```

Navbar items per role:

| Navbar item | LEP Admin | Country Admin | Country Officer |
|---|---|---|---|
| Dashboard | ✅ | ✅ | ✅ |
| Records | ✅ | ✅ | ✅ |
| Users | ✅ | ✅ | ❌ |
| Admin | ✅ | ❌ | ❌ |
| API docs | ✅ | ❌ | ❌ |
| Country badge (top right) | ❌ (scope shown by the dashboard country switcher) | e.g. `Essos` | e.g. `Essos` |
| Log out (sidebar bottom and user menu) | ✅ | ✅ | ✅ |

## 3. Key user flows

### 3.1 Officer registers a beneficiary

```mermaid
flowchart TD
    A["Officer opens S4 Records"] --> B["Clicks + New record"]
    B --> C["S5 form: country is fixed to Essos<br/>district + program lists show only Essos options"]
    C --> D["Submits"]
    D --> E{"Valid?"}
    E -- "No" --> F["Form re-renders with field errors<br/>e.g. reference format, duplicate"]
    F --> D
    E -- "Yes" --> G["Redirect to S6 detail<br/>flash: Record created"]
```

### 3.2 LEP Admin drills into a country

```mermaid
flowchart TD
    A["S2 Consolidated dashboard"] --> B["Clicks Ulthos card"]
    B --> C["S3 Ulthos dashboard"]
    C --> D["Clicks status 'pending_review' count"]
    D --> E["S4 Records list<br/>pre-filtered: country=ULT, status=pending_review"]
    E --> F["S6 Record detail → moves status to verified"]
```

### 3.3 Cross-country access attempt

```mermaid
flowchart TD
    A["Essos officer pastes a Westeros record URL"] --> B["Scoped lookup finds nothing"]
    B --> C["S8 404 page<br/>'Record not found'"]
```

## 4. Wireframes

### S1 Login (starter, unchanged apart from copy)

```
┌──────────────────────────────────────────────────────────┐
│  LEP Platform                                            │
├──────────────────────────────────────────────────────────┤
│                                                          │
│            ┌──────────────────────────────┐              │
│            │  Sign in                     │              │
│            │                              │              │
│            │  Username [________________] │              │
│            │  Password [________________] │              │
│            │                              │              │
│            │  [ Sign in ]                 │              │
│            │                              │              │
│            │  ⚠ Invalid credentials       │  ← on error  │
│            └──────────────────────────────┘              │
└──────────────────────────────────────────────────────────┘
```

Behaviour: login attempts are rate-limited. After too many attempts the user sees the S8 429 page.

### S2 Consolidated dashboard (LEP Admin)

```
┌──────────────────────────────────────────────────────────────────────┐
│ LEP Platform   Dashboard  Records  Users  Admin  API docs   [HQ] ▾ │
├──────────────────────────────────────────────────────────────────────┤
│ Consolidated overview                    Updated 2026-12-06 10:42   │
│                                                                      │
│ ┌──────────────┐ ┌──────────────┐ ┌──────────────┐ ┌──────────────┐ │
│ │ Total        │ │ Westeros     │ │ Essos        │ │ Ulthos       │ │
│ │   300        │ │   120        │ │    85        │ │    95        │ │
│ │ beneficiaries│ │ View →       │ │ View →       │ │ View →       │ │
│ └──────────────┘ └──────────────┘ └──────────────┘ └──────────────┘ │
│                                                                      │
│ By country and status                                                │
│ ┌──────────┬────────────┬──────────┬──────────┬────────┬──────────┐ │
│ │ Country  │ registered │ verified │ enrolled │ exited │ Total    │ │
│ ├──────────┼────────────┼──────────┼──────────┼────────┼──────────┤ │
│ │ Westeros │     30     │    40    │    45    │   5    │   120    │ │
│ │ Essos    │     20     │    25    │    35    │   5    │    85    │ │
│ │ Ulthos   │     25     │    30    │    35    │   5    │    95    │ │
│ ├──────────┼────────────┼──────────┼──────────┼────────┼──────────┤ │
│ │ Total    │     75     │    95    │   115    │  15    │   300    │ │
│ └──────────┴────────────┴──────────┴──────────┴────────┴──────────┘ │
│ (status columns are the union of all countries' configured statuses) │
└──────────────────────────────────────────────────────────────────────┘
```

All figures come from the aggregation service, so none are hardcoded. Each number links to S4 with filters already applied.

### S3 Country dashboard

```
┌──────────────────────────────────────────────────────────────────────┐
│ LEP Platform   Dashboard  Records  Users                  [Essos] ▾ │
├──────────────────────────────────────────────────────────────────────┤
│ Essos                                      Currency: ESD · UTC+3     │
│                                                                      │
│ ┌──────────────┐ ┌──────────────┐ ┌──────────────┐                   │
│ │ Total        │ │ Registered   │ │ Last 30 days │                   │
│ │    85        │ │ this month 12│ │    +18       │                   │
│ └──────────────┘ └──────────────┘ └──────────────┘                   │
│                                                                      │
│ By status            By program               By district            │
│ ┌──────────────┬──┐ ┌───────────────────┬──┐ ┌──────────────┬──┐    │
│ │ registered   │20│ │ Cash Transfers    │40│ │ Meereen      │35│    │
│ │ verified     │25│ │ School Feeding    │30│ │ Braavos      │30│    │
│ │ enrolled     │35│ │ Livelihoods       │15│ │ Volantis     │20│    │
│ │ exited       │ 5│ └───────────────────┴──┘ └──────────────┴──┘    │
│ └──────────────┴──┘                                                  │
│                                              [ View records → ]      │
└──────────────────────────────────────────────────────────────────────┘
```

LEP Admins also see a "← Back to consolidated" link and a selector to switch country.

### S4 Records list

```
┌──────────────────────────────────────────────────────────────────────┐
│ LEP Platform   Dashboard  Records  Users                  [Essos] ▾ │
├──────────────────────────────────────────────────────────────────────┤
│ Records (85)                                       [ + New record ] │
│                                                                      │
│ Search ref [__________]  Status [All ▾]  Program [All ▾]             │
│ District [All ▾]  From [yyyy-mm-dd] To [yyyy-mm-dd]   [Filter][Reset]│
│ (LEP Admin also sees:  Country [All ▾])                              │
│                                                                      │
│ ┌────────────┬──────────┬────────────────┬────────────┬────────────┐ │
│ │ Reference  │ District │ Program        │ Status     │ Registered │ │
│ ├────────────┼──────────┼────────────────┼────────────┼────────────┤ │
│ │ ESS-000085 │ Meereen  │ Cash Transfers │ registered │ 2026-12-05 │ │
│ │ ESS-000084 │ Braavos  │ School Feeding │ verified   │ 2026-12-04 │ │
│ │ …          │          │                │            │            │ │
│ └────────────┴──────────┴────────────────┴────────────┴────────────┘ │
│                                                                      │
│            « Prev   Page 1 of 4   Next »        25 per page          │
│                                                                      │
│ Empty state: "No records match these filters."  [Reset filters]      │
└──────────────────────────────────────────────────────────────────────┘
```

### S5 New record

```
┌──────────────────────────────────────────────────────────────────────┐
│ New record                                                           │
│                                                                      │
│ Country               [Essos]  (read-only for country users)         │
│                       [Select country ▾]  (LEP Admin only)           │
│ Beneficiary reference [ESS-______]                                   │
│                       ⚠ Must match format ESS-000000                 │
│ District              [Meereen ▾]   ← only this country's districts  │
│ Program               [Cash Transfers ▾] ← only active programs      │
│ Registration date     [2026-12-06]                                   │
│                                                                      │
│ Country-specific fields (rendered from CountryConfiguration)         │
│   e.g. Ulthos: Household size [__]  (required, ≥ 1)                  │
│                                                                      │
│ [ Save record ]   [ Cancel ]                                         │
│                                                                      │
│ Error states:                                                        │
│  • "A record with this reference already exists in Essos."           │
│  • "District does not belong to Essos."                              │
│  • "Registration date cannot be in the future."                      │
└──────────────────────────────────────────────────────────────────────┘
```

The country-specific fields are generated from the configuration, which shows that adding a country-specific field needs no template code.

### S6 Record detail and status change

```
┌──────────────────────────────────────────────────────────────────────┐
│ ← Records                                                            │
│ ESS-000084                                         Status: verified  │
│                                                                      │
│ Country            Essos                                             │
│ District           Braavos                                           │
│ Program            School Feeding                                    │
│ Registration date  2026-12-04                                        │
│ Created by         essos_officer · 2026-12-04 09:12                  │
│ Extra fields       —                                                 │
│                                                                      │
│ Move status                                                          │
│ Allowed next: [ enrolled ]  [ rejected ]   ← from country workflow   │
│                                                                      │
│ ⚠ "Transition verified → exited is not allowed in Essos."  ← on error│
└──────────────────────────────────────────────────────────────────────┘
```

Only the transitions this country allows are shown as buttons. The server checks the transition again on submit.

### S7 Users list (LEP Admin and Country Admin)

```
┌──────────────────────────────────────────────────────────────────────┐
│ Users (4)                         Role [All ▾]  Country [All ▾]*     │
│                                                    *LEP Admin only   │
│ ┌────────────────┬──────────────────┬──────────┬────────┐            │
│ │ Username       │ Role             │ Country  │ Active │            │
│ ├────────────────┼──────────────────┼──────────┼────────┤            │
│ │ essos_admin    │ Country Admin    │ Essos    │   ✓    │            │
│ │ essos_officer  │ Country Officer  │ Essos    │   ✓    │            │
│ └────────────────┴──────────────────┴──────────┴────────┘            │
│ Add user and Edit open in-app forms (role-limited; see S7 notes).    │
└──────────────────────────────────────────────────────────────────────┘
```

### S8 Error pages

```
┌───────────────────────────────┐ ┌───────────────────────────────┐ ┌───────────────────────────────┐
│ 403 · Not allowed             │ │ 404 · Not found               │ │ 429 · Slow down               │
│                               │ │                               │ │                               │
│ You don't have access to this │ │ We couldn't find that page or │ │ Too many requests. Try again  │
│ page.                         │ │ record.                       │ │ in 60 seconds.                │
│ [ Back to dashboard ]         │ │ [ Back to dashboard ]         │ │                               │
└───────────────────────────────┘ └───────────────────────────────┘ └───────────────────────────────┘
```

Error pages never show stack traces, internal IDs, or whether a record exists in another country.

## 5. UI conventions

- Bootstrap components only: cards, tables, forms, alerts, pagination. Custom CSS lives in `static/css/app.css`.
- Forms use Django forms that call the same validation services as the API serializers.
- Flash messages report the result of an action, such as "Record created" or "Status updated".
- Every list has an empty state. Every form shows errors next to the field.
- Accessibility basics: labelled inputs, visible focus, status shown as text and not only by colour.
- Optional, if time allows: HTMX filtering on S4, and a Chart.js status chart on S2 and S3.
