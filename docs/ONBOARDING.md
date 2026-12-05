# Developer onboarding

The application uses FastAPI, async SQLAlchemy, and a React/TypeScript frontend. Start with [README](../README.md), [architecture](ARCHITECTURE.md), [data flow](DATA_FLOW.md) and [API contracts](API_CONTRACTS.md).

## Set up a local checkout

Use Python 3.11 or later; CI currently runs Python 3.12.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

For API development, set `SCHEDULER_ENABLED=false` and
`SYNC_EXECUTION_ENABLED=false` in `.env` to prevent scheduled and manual live
sync. Configure isolated telemetry `DATABASE_URL` and module `DATABASE_URL_2`
(default `sqlite+aiosqlite:///./data/modules.db`). Use separate databases for
the two migration chains. Do not point development at production databases.
Apply the migrations and choose an unused local port:

```powershell
alembic upgrade head
alembic -c alembic-modules.ini upgrade head
python -m uvicorn app.main:app --host 127.0.0.1 --port 8082
```

Open `http://localhost:8082/`. The same listener serves built assets from
`frontend/` and `/api/v1`. Node is required to change and build the React UI in
`frontend-revamp/`, but not to serve an existing build. The Windows supervisor
is described in [deployment](DEPLOYMENT.md).
Check `/ready` for telemetry and `/ready/modules` for the three module workspaces.

## Where to work

- `frontend-revamp/src/`: the only editable current UI; run `npm run build` in `frontend-revamp/` to update served files in `frontend/`.
- `frontend-revamp/src/api.ts`: same-origin API client; `window.ITOM_API_BASE` overrides the base.
- `not-in-use/legacy-frontend/`: local, ignored archive of the retired UI; not served or used by active tests.
- `app/api/v1/endpoints/`, `app/services/`, `app/repositories/`: routes, orchestration and database queries.
- `src/sync/graph_client.py`, `src/sync/solarwinds_client.py`, `app/services/telemetry_sources.py`: live extraction and normalization.
- `app/models/`, `alembic/`: schema and migrations.

Keep metrics source-backed, escape untrusted values in HTML, and preserve the distinction between unavailable telemetry and zero results. Do not hardcode fleet sizes.

## Verification

Install `requirements-test.txt` and run `python -m pytest tests/ -q -ra`. The complete offline suite uses isolated fixtures and does not require live credentials, snapshot files or a running portal. CI runs this suite.

Optional browser journeys use `requirements-browser.txt` and `--run-browser`; they start a temporary seeded portal on an ephemeral port. See [the testing guide](../tests/README.md) for commands, requirement coverage and documented expected failures.
