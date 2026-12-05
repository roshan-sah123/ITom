# Sync adapter clients

`src/sync` contains lower-level adapter clients for source extraction and
normalization: Microsoft Graph/Intune, SolarWinds SWIS, shared transport
settings, payload generation, and utility loaders.

## Responsibilities

- Authenticate and communicate with configured external sources.
- Paginate and normalize source records without manufacturing telemetry.
- Enforce read-only SWIS behavior, TLS verification, and proxy policy.
- Expose stable source identity inputs for orchestration validation.

This is not the sync workflow owner. `app/services` orchestrators invoke these
clients, validate complete snapshots, lock execution, reconcile records,
authorize retirement, and record audit outcomes.

Never use a live client as a smoke test. Use isolated mocks and block external
requests during normal test runs.

## Checks

```powershell
python -m pytest tests/test_graph_client_contract.py tests/test_swql_security.py tests/test_source_request_safety.py -q
```
