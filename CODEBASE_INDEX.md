# ITOM Codebase Index

Agent-oriented map of the current repository. Paths below are runtime source,
not recommended locations for databases, backups, credentials, or logs.

## Safety and source of truth

- Read `AGENTS.md`, `docs/ARCHITECTURE.md`, and
  `docs/PLATFORM_EXECUTION_LEDGER.md` before changing behavior.
- Preserve unrelated worktree changes and existing runtime directory names.
- Keep credentials in runtime environment configuration; never add them here.
- Production uses loopback port **8080**. The isolated staging workflow uses
  **8081**, PostgreSQL **55432**, and separate experimental databases.
- Staging is not a copy of production and must not receive production
  credentials or data.
- Source-backed values, unavailable states, and per-source freshness are
  contracts. Do not replace missing telemetry with invented values.

## Runtime flow

`frontend-revamp/src` → generated `frontend/` → FastAPI → `app/api` →
`app/services` → `app/repositories` → `app/models` and configured databases.

Telemetry collection is a separate flow:
`app/workers/scheduler.py` → `app/services` orchestrators → source adapter
clients in `src/sync` → validation and atomic persistence.

## Repository map

| Path | Owns / contains |
| --- | --- |
| `app/main.py` | FastAPI lifespan, middleware, routes, and portal serving |
| `app/core/` | Configuration, database sessions, security, and middleware |
| `app/api/` | HTTP route definitions and request validation |
| `app/services/` | Application and sync orchestration; coordinates adapters and repositories |
| `app/repositories/` | SQLAlchemy reads, writes, aggregates, and persistence queries |
| `app/models/` | SQLAlchemy persistence models |
| `app/schemas/` | Pydantic response and transport schemas |
| `app/workers/` | APScheduler lifecycle and periodic sync entry point |
| `src/sync/` | Microsoft Graph, SolarWinds SWIS, transport, and adapter clients |
| `frontend-revamp/src/` | Editable React/TypeScript portal source |
| `frontend/` | Built static assets served by FastAPI/NGINX |
| `alembic/` | Primary telemetry migration chain |
| `alembic-modules.ini` | Separate module migration configuration |
| `scripts/` | Startup, staging, sync, connectivity, and operational utilities |
| `tests/` | Isolated backend, API, migration, connector, and optional browser tests |
| `docs/` | Architecture, contracts, operations, and decisions |
| `data/` | Ignored local/runtime databases and staging material; do not move them |
| `backups/`, `exports/`, `logs/` | Ignored operator data; preserve in place |

## Change boundaries

### API

Add transport behavior in `app/api`; keep route bodies thin. Delegate business
coordination to `app/services`, database access to `app/repositories`, and JSON
shape definitions to `app/schemas`.

### Sync

`src/sync` adapter clients own source protocol, extraction, transport, and
normalization helpers. `app/services` owns orchestration, complete-snapshot
validation, locking, reconciliation, retirement, and audit outcomes. Keep
SolarWinds extraction read-only and reject missing or duplicate identities.

### Persistence

Use the existing async SQLAlchemy engines. The primary telemetry and module
databases are configured separately through `DATABASE_URL` and `DATABASE_URL_2`;
do not assume their session factories imply physically separate databases.
Schema changes require the applicable Alembic chain and a rollback review.

### Frontend

Make UI changes only in `frontend-revamp/`. React should display API evidence
states without raw-HTML injection or demo fallback metrics. The build writes
deployable assets to `frontend/`.

## Common commands

Run from the repository root unless noted.

```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8082
python -m pytest tests/ -q -ra
python -m pytest tests/test_scheduler_and_locking.py tests/test_staging_configuration.py tests/test_api_contracts.py -q
python scripts/provision_experimental.py
scripts/start_staging_8081.ps1 -Python <python.exe>
npm --prefix frontend-revamp ci
npm --prefix frontend-revamp test
npm --prefix frontend-revamp run build
python -m pytest tests/browser/test_figma_revamp.py --run-browser -q
```

Run the staging command only for the isolated 8081 environment. Never substitute
it for a production smoke test. Live source commands need authorized credentials
and are not validation shortcuts.

## Key verification entry points

- Backend/API: `tests/test_api_contracts.py`
- Sync locking and scheduler: `tests/test_scheduler_and_locking.py`
- Staging isolation: `tests/test_staging_configuration.py`
- Migrations: `tests/test_migration_contracts.py`
- Connector safety: `tests/test_source_request_safety.py`,
  `tests/test_swql_security.py`, and connector-specific tests
- React data: `frontend-revamp/tests/`
- Browser: `tests/browser/test_figma_revamp.py`

## Start-here documents

1. `AGENTS.md` — repository-specific operating rules.
2. `docs/ARCHITECTURE.md` — component responsibilities and request/data flow.
3. `docs/PLATFORM_EXECUTION_LEDGER.md` — isolation, checks, and release gate.
4. `docs/API_CONTRACTS.md` — endpoint behavior.
5. `docs/DATA_FLOW.md` — source-to-persistence behavior.
6. `docs/DEPLOYMENT.md` — supported deployment paths.
7. `.agents/PROJECT_INDEX.md` — compressed task-routing guide.
