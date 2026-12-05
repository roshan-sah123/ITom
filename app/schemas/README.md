# Schemas

Pydantic v2 schemas define shared response envelopes, pagination, freshness
metadata, serializers, and domain transport shapes for the FastAPI API.

## Responsibilities

- Describe JSON-safe request/response contracts.
- Reuse common pagination and error structures.
- Keep persistence details separate from clients and browser view models.
- Preserve optional evidence states rather than coercing unavailable values.

Schemas should not perform SQL queries or external source calls. Public changes
need matching API tests and, when consumed by the portal, frontend checks.

## Checks

```powershell
python -m pytest tests/test_api_contracts.py -q
```
