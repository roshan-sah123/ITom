# API layer

Versioned FastAPI routes live here. `v1/router.py` registers endpoint modules
under `/api/v1`; root health and portal mounting are configured in `app/main.py`.

## Responsibilities

- Validate HTTP path, query, body, and dependency inputs.
- Translate service outcomes into API responses and status codes.
- Keep route handlers thin; delegate behavior to `app/services`.
- Preserve established schemas and read-only telemetry semantics.

## Boundaries

Routes may call services and schemas. They should not own source extraction,
SQL queries, reconciliation, or scheduler lifecycle. Freshness failures and
empty datasets remain observable rather than becoming invented values.

## Checks

```powershell
python -m pytest tests/test_api_contracts.py -q
```

See `docs/API_CONTRACTS.md` for public behavior.
