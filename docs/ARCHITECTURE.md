# ITOM Portal Architecture

The ITOM portal collects Microsoft Intune and SolarWinds telemetry, stores a common inventory, and serves dashboards through a database-backed REST API. This guide follows the current implementation rather than historical snapshots or prototype pages.

## Architecture diagram

```mermaid
flowchart TD
    I[Microsoft Intune via Graph API] --> T[Source adapters: normalize device data]
    S[SolarWinds Orion via SWIS API] --> T
    W[Background scheduler: every 10 minutes] --> T
    T --> SY[Sync service: validate and update inventory]
    SY --> DB[(Database: inventory, history, sync logs)]
    DB --> R[Repositories: database queries]
    R --> B[Services: application logic]
    B --> A[FastAPI: REST endpoints]
    A --> F[Browser: dashboards, charts, tables]
```

There are two independent flows: scheduled collection updates the database, and browser requests read its latest stored snapshot. Opening a dashboard does not trigger a new source extraction. The default collection interval is 600 seconds, configurable through `SYNC_INTERVAL_SECONDS`.

## Frontend

The current frontend is the Figma-based React/TypeScript application in `frontend-revamp/`. Vite builds static assets into `frontend/`, which FastAPI and NGINX serve without a Node runtime.

| Entry point | Responsibility |
| --- | --- |
| `frontend-revamp/src/App.tsx` | Current workspace layout and navigation |
| `frontend-revamp/src/Inventory.tsx` | Inventory, device inspection, and sync history |
| `frontend-revamp/src/data.ts` | Source-backed view models and chart distributions |
| `frontend-revamp/src/api.ts` | Shared FastAPI client and snapshot loading |
| `frontend-revamp/src/index.css` | Current Figma portal styling |
| `frontend/index.html`, `frontend/revamp-assets/` | Generated deployment output |

The API client uses `/api/v1` on the current origin. `window.ITOM_API_BASE` can override this selection. Failed requests propagate errors instead of silently substituting static JSON.

## Backend request flow

```mermaid
sequenceDiagram
    participant UI as Browser
    participant API as FastAPI endpoint
    participant Service as CIService
    participant Repo as CIRepository
    participant DB as Database
    UI->>API: GET /api/v1/cmdb/cis?page=1&page_size=25
    API->>API: Validate query parameters
    API->>Service: get_cis_paginated(...)
    Service->>Repo: Fetch matching records and count
    Repo->>DB: SQL query
    DB-->>Repo: Rows and total
    Repo-->>Service: Query result
    Service-->>API: JSON-safe items and pagination
    API-->>UI: JSON response
```

| Layer | Location | Responsibility |
| --- | --- | --- |
| Application | `app/main.py` | Lifespan, scheduler startup, middleware, route registration |
| Routes | `app/api/v1/endpoints/` | HTTP input validation and endpoint routing |
| Services | `app/services/` | Application logic, ingestion, response coordination |
| Repositories | `app/repositories/` | SQLAlchemy database queries and aggregates |
| Models | `app/models/` | Persistent table definitions |
| Schemas | `app/schemas/` | Response structures and JSON serialization |
| Core | `app/core/` | Configuration, database sessions, middleware, security helpers |

Summary values are computed from the database. An unavailable dataset can return HTTP 503. Inventory routes reject write methods; the separate sync trigger can start ingestion into the portal's own database.

## Collection and reconciliation

1. `app/workers/scheduler.py` invokes `SyncService` on the configured interval.
2. Source adapters in `app/services/telemetry_sources.py` call the clients in `src/sync/graph_client.py` and `src/sync/solarwinds_client.py`.
3. The adapters normalize different source fields into common configuration-item dictionaries and validate snapshot identities.
4. `app/services/sync_service.py` inserts or updates current inventory. PostgreSQL uses a transaction-scoped advisory lock to prevent overlapping sync execution; the non-PostgreSQL fallback lock is process-local.
5. A SHA-256 fingerprint of status and health tier controls transition-history writes. CPU or RAM changes alone do not create a new status-history row.
6. A validated complete source snapshot can retire missing assets by marking them inactive. Failed or incomplete extraction must not authorize retirement.
7. Each source has its own sync audit record, so one source succeeding cannot make another source appear fresh.

The normal scheduler fetches live source data directly. `FixtureSource` is an explicit offline/test adapter, not the default ingestion path or an automatic outage fallback.

The connector boundary rejects missing and duplicate canonical identities before a snapshot can authorize retirement. `SYNC_EXECUTION_ENABLED=false` blocks both manual and service-level sync; `SCHEDULER_ENABLED=false` separately disables scheduling. See [the execution ledger](PLATFORM_EXECUTION_LEDGER.md) for the isolated 8081 environment and release gates.

## Database

CMDB means Configuration Management Database. A configuration item (CI) is a tracked asset such as a laptop, server, or switch.

| Table | Purpose |
| --- | --- |
| `configuration_items` | Current inventory, source identity, status, health, attributes, and retirement state |
| `ci_relationships` | Relationships between assets |
| `ci_status_history` | Status/health transitions and reconciliation events |
| `sync_runs` | Per-source outcomes, timestamps, duration, and record counts |
| `sync_error_logs` | Sync failure details |

The telemetry database is selected by `DATABASE_URL`, with PostgreSQL and SQLite supported.
SQLAlchemy provides asynchronous sessions and queries. The existing migration
chain in `alembic/` and primary sessions remain responsible for telemetry,
locations, ingestion and history. Non-production startup can create missing
primary telemetry tables; production schema changes require migrations.
SQLite remains supported for explicitly configured local/test telemetry.

Vendor Management, Knowledge Centre and workbook Assets use a separate engine
and session factory selected by `DATABASE_URL_2` (default
`sqlite+aiosqlite:///./data/modules.db`). Their five tables and separate
`module_alembic_version` are initialized with
`alembic -c alembic-modules.ini upgrade head`. The configured backend may be
SQLite or PostgreSQL. Separate session factories do not guarantee separate
databases: the URLs determine the actual targets. Use separate databases when
initializing the two migration chains, which contain overlapping historical
module tables. There is no fallback or automatic copy of old data. `/ready` checks primary readiness;
`/ready/modules` checks module schema/write readiness. See
[deployment](DEPLOYMENT.md#separate-module-database) for persistence and cutover.

History is change-oriented; it is not a complete sample of every performance measurement.

## Deployment

| Mode | Frontend | Backend | Persistence |
| --- | --- | --- | --- |
| Docker Compose | NGINX serves `frontend/`, normally exposed on port 8080 | Internal FastAPI port 8000; NGINX forwards `/api/` | PostgreSQL telemetry + persistent module SQLite volume |
| Local supervisor | FastAPI serves `frontend/` on port 8080 | Same Uvicorn listener serves the API | Telemetry and module databases selected by runtime configuration |

See `docker-compose.yml`, `nginx.conf`, and `scripts/local_itom_supervisor.py` for the actual wiring. Credentials and source connectivity are required for live extraction; the diagram does not imply that a running API has successfully synchronized.

## Freshness and reliability

`/api/v1/system/freshness` reports source data freshness. Middleware also adds freshness headers. A database may contain records while a source is unreachable, so availability and freshness must be shown separately. Failed extraction does not count as a successful refresh.

## Historical code

The former HTML/CSS/JavaScript frontend, standalone pages, old exports and legacy-only UI tests are kept locally in `not-in-use/legacy-frontend/`. That directory is ignored by Git, excluded from Docker builds and outside the served frontend. Historical specifications and reports remain under `docs/archive/legacy-2026-09/`. All current UI changes belong in `frontend-revamp/`.

## Suggested reading order

Follow one feature: `frontend-revamp/src/Inventory.tsx` → `frontend-revamp/src/api.ts` → `app/api/v1/endpoints/intune.py` → `app/services/ci_service.py` → `app/repositories/ci_repository.py`. Then read `app/services/telemetry_sources.py` and `app/services/sync_service.py` to learn how those records arrive.
