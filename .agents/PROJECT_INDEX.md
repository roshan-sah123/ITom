# Agent Project Index

Use these paths to route work without relocating runtime directories.

| Task | Start here |
| --- | --- |
| API or HTTP contract | `app/api/`, then `app/services/` |
| Business/application orchestration | `app/services/` |
| Sync orchestration and reconciliation | `app/services/sync_service.py`, `app/services/telemetry_sources.py` |
| Source protocol and adapter clients | `src/sync/` |
| Database queries | `app/repositories/` |
| Persistence shape | `app/models/` and migrations |
| API serialization | `app/schemas/` |
| Scheduling | `app/workers/scheduler.py` |
| Current UI | `frontend-revamp/src/` |
| Deployed UI output | `frontend/` |
| Backend tests | `tests/` |
| Frontend data tests | `frontend-revamp/tests/` |

## Guardrails

- Production is isolated on port 8080; staging is isolated on port 8081.
- Do not point staging at production databases or source credentials.
- Keep `src/sync` as adapter-client code and `app/services` as orchestrators.
- Preserve freshness, failed/partial snapshot, and unavailable-data semantics.
- SolarWinds SWIS access is GET/SELECT-only and retains TLS verification.
- Current UI work belongs only in `frontend-revamp/`; build output belongs in
  `frontend/`.
- Do not move or edit local data, backups, logs, exports, or credential files.
- Read `AGENTS.md`, `docs/ARCHITECTURE.md`, and
  `docs/PLATFORM_EXECUTION_LEDGER.md` first.

## Smallest checks

```powershell
python -m pytest tests/test_<area>.py -q
npm --prefix frontend-revamp test
npm --prefix frontend-revamp run build
```

For cross-layer or release work, use the focused command set in
`docs/PLATFORM_EXECUTION_LEDGER.md`.
