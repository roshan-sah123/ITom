# 1. Keep the modular-monolith repository layout

- Status: Accepted
- Date: 2026-12-06

## Context

The portal combines FastAPI routes, orchestration, persistence, source
connectors, a React client, and operational tooling. Existing runtime paths and
deployment wiring are active contracts, so a physical package restructuring
would be breaking work.

## Decision

Retain the current directories as a modular monolith with explicit ownership:

- `app/api` handles HTTP transport.
- `app/services` orchestrates application and synchronization workflows.
- `app/repositories`, `app/models`, and `app/schemas` own persistence access,
  persistence shape, and API shape respectively.
- `app/workers` schedules service execution.
- `src/sync` provides source adapter clients and transport helpers.
- `frontend-revamp/src` is the editable UI; `frontend` is built deployment
  output.

Document boundaries with indexes and local README files rather than moving
runtime code, databases, backups, logs, exports, credentials, or deployment
paths.

## Consequences

New code follows existing boundaries and tests the closest contract. Source
orchestration remains separate from adapter-client protocol logic. A future
physical restructure requires a separate compatibility and deployment plan.

Production remains isolated on port 8080. Experimental validation uses the
isolated 8081 workflow, PostgreSQL listener 55432, and separate databases.

## Verification

Use focused pytest tests for backend changes, frontend package tests/build for
UI changes, and the isolated 8081 checks in
`docs/PLATFORM_EXECUTION_LEDGER.md` before any release.
