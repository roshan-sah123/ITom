# Repository layer

Repositories own SQLAlchemy queries and persistence-oriented aggregates. They
receive the async session supplied by the caller and return domain rows,
counts, or summaries.

## Responsibilities

- Encapsulate selects, updates, joins, pagination, and database aggregates.
- Keep SQL details out of routes and most service decisions.
- Preserve cross-dialect PostgreSQL/SQLite behavior used by production and tests.
- Surface datastore failures without exposing credentials or diagnostics.

Repositories should not call external sources, schedule jobs, or construct
browser-specific response models.

## Checks

```powershell
python -m pytest tests/test_persistence_contracts.py tests/test_api_contracts.py -q
```
