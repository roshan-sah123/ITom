# Persistence models

This directory defines SQLAlchemy 2.0 models for the current telemetry and
module databases. `base.py` provides shared declarative and cross-dialect UUID
and JSON types.

## Responsibilities

- Define table, column, relationship, and indexing shape.
- Register primary telemetry models before metadata/schema operations.
- Preserve stable source identities, timestamps, audit history, and retirement
  state.

Models must not contact external APIs or own HTTP/scheduler behavior. Schema
changes require the applicable Alembic migration; do not rely on development
auto-creation as a production migration strategy.

## Checks

```powershell
python -m pytest tests/test_persistence_contracts.py tests/test_migration_contracts.py -q
```
