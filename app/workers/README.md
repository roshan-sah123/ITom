# Workers

`scheduler.py` owns APScheduler creation and periodic invocation of
`SyncService`. Application lifespan code starts and stops the scheduler.

## Responsibilities

- Schedule telemetry runs at `SYNC_INTERVAL_SECONDS`.
- Open the configured async database session for each run.
- Respect `SCHEDULER_ENABLED` and the sync execution gate.
- Avoid overlapping jobs through scheduler and service lock controls.

Workers do not define HTTP contracts or source-client transport behavior.
The scheduler must remain disabled in isolated tests and staging unless a
test specifically authorizes execution.

## Checks

```powershell
python -m pytest tests/test_scheduler_and_locking.py tests/test_staging_configuration.py -q
```
