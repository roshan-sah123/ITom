# ITOM Portal

ITOM Portal collects infrastructure and endpoint telemetry from Microsoft Intune and SolarWinds Orion, reconciles it into a database-backed configuration management database (CMDB), and presents the inventory and operational summaries in a browser portal and read-oriented REST API. Collection runs in the backend scheduler; opening the UI reads the stored snapshot and does not itself refresh a source.

## Quick start

### Local development

Requires Python 3.11 or later (the project dependencies and container image target Python 3.11). Create a virtual environment, install dependencies, and configure `.env` from `.env.example`:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

For isolated development, set `SCHEDULER_ENABLED=false` and
`SYNC_EXECUTION_ENABLED=false`, and configure separate non-production
`DATABASE_URL` and `DATABASE_URL_2` databases. Apply both migration chains as
described in [onboarding](docs/ONBOARDING.md). Live ingestion requires source
credentials and explicit operator action. Choose a free port; for example:

```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8082
```

The API documentation is at [http://127.0.0.1:8082/docs](http://127.0.0.1:8082/docs). Check liveness at `/healthz`, database readiness at `/ready` and `/ready/modules`, and source freshness at `/api/v1/system/freshness`.

Open `http://127.0.0.1:8082/` for the portal. FastAPI serves `frontend/` and the API on the same origin; a separate static server is unnecessary. Avoid using the production port 8080 for development.

The portal uses the supplied Figma React design, connected to the existing API. All UI work belongs in `frontend-revamp/`. To edit it, run `npm ci`, `npm test`, and `npm run build` there; the build updates the static files in `frontend/`. Node.js is needed only for frontend development and builds, not to serve the deployed portal. The retired UI is preserved locally in `not-in-use/legacy-frontend/`, ignored by Git and excluded from the web server and Docker builds. See [frontend integration](docs/FRONTEND_REVAMP.md).

The frontend API client supports `window.ITOM_API_BASE` when a separately hosted UI needs another API origin. See [deployment](docs/DEPLOYMENT.md) for supported local supervisor and container setups.

### Docker Compose

With Docker Compose installed, start PostgreSQL, the API, and NGINX:

```bash
docker compose up --build -d
```

Open `http://localhost:8080`. Compose exposes the portal through NGINX, which serves `frontend/` and proxies `/api/` to the internal FastAPI service. Configure secrets and source settings through the deployment environment before using live sync; see [.env.example](.env.example) and [deployment](docs/DEPLOYMENT.md).

## What the application contains

- **Portal:** Figma React source in `frontend-revamp/`, with deployable static output in `frontend/`. Retired frontend files are kept outside the application in the ignored `not-in-use/` directory.
- **API:** FastAPI endpoints under `/api/v1` for CMDB, Intune, SolarWinds, analytics, freshness, and sync history.
- **Ingestion:** APScheduler invokes the sync service on `SYNC_INTERVAL_SECONDS` (default 600 seconds). Intune Graph and SolarWinds SWIS adapters normalize source records before persistence.
- **Persistence:** asynchronous SQLAlchemy models and repositories; PostgreSQL is the production target, with SQLite support for local development and tests. Alembic migrations are under `alembic/`.
- **Operational history:** source-specific sync runs, errors, and status/health transitions are stored for freshness and audit views.

```mermaid
flowchart LR
    I[Intune Graph] --> A[Source adapters]
    S[SolarWinds SWIS] --> A
    C[Scheduler or manual sync] --> A
    A --> W[Sync service]
    W --> D[(PostgreSQL / SQLite)]
    D --> R[Repositories and services]
    R --> API[FastAPI /api/v1]
    API --> UI[Browser portal]
```

## Important data behavior

- A domain with no ingested records may return **503**. The API does not manufacture empty-looking KPI values.
- Freshness is a response body state (`FRESH`, `STALE`, or `UNKNOWN`). Check it separately from process health before presenting metrics.
- Location analytics are limited by source coverage. Intune does not provide the site attribute used for SolarWinds location reporting; inspect the API's location coverage fields.
- Infrastructure location browsing uses SolarWinds' exact regular group hierarchy and native statuses. A group click lists unique devices across all its subgroups; Intune and combined canonical scorecards remain available in the View selector. See [SolarWinds location browsing](docs/SOLARWINDS_LOCATION_ROWS.md).
- Assets absent from a validated complete source snapshot can be marked inactive and retained for audit. Failed or partial extraction must not be treated as authority to retire assets.
- Inventory APIs are read-only. Sync operations are separate endpoints and can trigger external source calls; protect them appropriately when exposing the service.

## Common commands

| Purpose | Command |
| --- | --- |
| Start isolated API | `python -m uvicorn app.main:app --host 127.0.0.1 --port 8082` |
| Install test dependencies | `python -m pip install -r requirements-test.txt` |
| Run offline test suite | `python -m pytest tests/ -q -ra` |
| Apply migrations | `alembic upgrade head` |
| Start container stack | `docker compose up --build -d` |
| Stop container stack | `docker compose down` |
| Check source connectivity | `python scripts/check_live_connectivity.py` |
| Run a source sync | `python scripts/run_live_sync.py --source solarwinds` or `--source intune` |

Use the commands above according to the configured environment. Live connectivity and sync commands require valid credentials and contact configured external systems.

## Repository map

| Path | Purpose |
| --- | --- |
| `frontend/` | Built browser application and static deployment assets |
| `frontend-revamp/` | Editable React frontend, build configuration, and data mapping tests |
| `app/api/v1/endpoints/` | Versioned HTTP routes |
| `app/services/` | Application and sync orchestration |
| `app/repositories/` | Database reads and aggregates |
| `app/models/`, `app/schemas/` | Persistence models and API serialization |
| `app/workers/` | Scheduler and periodic sync entry point |
| `src/sync/` | Intune Graph, SolarWinds SWIS, and source adapter clients |
| `alembic/` | Database migrations |
| `scripts/` | Operations, local startup, and connectivity utilities |
| `tests/` | Unit and integration checks |
| `docs/` | Architecture, data flow, deployment, API, and onboarding guides |

## Further documentation

- [Simple guides](docs/README.md) — inventory locations, daily use, testing and workspace maintenance.
- [Decision metrics](docs/DECISION_METRICS.md) — overview definitions, evidence guardrails and operational interpretation.
- [Architecture](docs/ARCHITECTURE.md) — runtime components, request flow, synchronization, and data model.
- [API contracts](docs/API_CONTRACTS.md) — endpoint contract details.
- [Data flow](docs/DATA_FLOW.md) — source-to-database processing.
- [Deployment](docs/DEPLOYMENT.md) — container and local service operation.
- [Testing](tests/README.md) — isolated test commands, requirement coverage and known defects.
- [Onboarding](docs/ONBOARDING.md) — codebase orientation and developer workflow.
- [Troubleshooting](docs/TROUBLESHOOTING.md) — common operational failures.
- [Project context](docs/PROJECT_CONTEXT.md) — product scope and implementation context.

## Security and deployment

Keep `.env` out of version control and use unique credentials and a strong `SECRET_KEY` outside development. Restrict network access and configure explicit CORS origins when deploying. The sync trigger can initiate external API calls, so do not expose it to untrusted clients without access controls. Review the current security and operational requirements in [deployment](docs/DEPLOYMENT.md) before placing the service on a shared network.

Historical prototype specifications and implementation reports are retained under [docs/archive](docs/archive/legacy-2026-09/README.md). Current cleanup details are in [the workspace cleanup report](docs/cleanup-reports/WORKSPACE_CLEANUP_2026-10-23.md).
