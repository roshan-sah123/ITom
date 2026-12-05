# Tests

Default discovery covers production Python implementations with isolated
databases, disabled scheduling, cleared credentials, and blocked unexpected
live source requests.

## Run

```powershell
python -m pip install -r requirements-test.txt
python -m pytest tests/ -q -ra
```

Focused tests can be run by path. `tests/conftest.py` provides primary fixtures;
browser journeys are ignored unless `--run-browser` is supplied.

## Coverage map

| Area | Starting tests |
| --- | --- |
| API contracts | `test_api_contracts.py`, `test_location_and_network_contracts.py` |
| Sync/reconciliation | `test_snapshot_reconciliation.py`, `test_ingestion_scenarios.py` |
| Scheduler/locking | `test_scheduler_and_locking.py` |
| Persistence/migrations | `test_persistence_contracts.py`, `test_migration_contracts.py` |
| Source safety | `test_graph_client_contract.py`, `test_swql_security.py`, `test_source_request_safety.py` |
| Staging isolation | `test_staging_configuration.py` |
| Served frontend | `test_current_frontend.py`, `test_single_port_portal.py` |

## Browser journeys

```powershell
python -m pytest tests/browser/test_figma_revamp.py --run-browser -q
```

Browser tests start an isolated portal on an ephemeral loopback port; they do
not use production port 8080 or production telemetry. Current frontend data
checks live in `frontend-revamp/tests/`.

`verify_*.py` utilities inspect explicitly supplied/configured snapshots and are
operator evidence, not the default pytest suite.
