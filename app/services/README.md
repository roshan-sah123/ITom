# Services layer

`app/services` contains application orchestrators and source coordination.
Routes and the scheduler use these services instead of embedding workflows in
transport code.

## Responsibilities

- Coordinate API use cases and repository calls.
- Orchestrate sync extraction, validation, locking, reconciliation, retirement,
  cache invalidation, and per-source audit outcomes.
- Adapt source records into domain inputs while preserving provenance.
- Keep incomplete or failed snapshots from authorizing retirement.

`src/sync` contains the lower-level adapter clients and transport helpers;
services decide when and how those clients are invoked and persisted.

## Checks

```powershell
python -m pytest tests/test_scheduler_and_locking.py tests/test_snapshot_reconciliation.py -q
```

Connector work also needs the relevant source-safety tests.
