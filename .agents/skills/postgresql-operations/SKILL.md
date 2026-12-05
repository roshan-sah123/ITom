---
name: postgresql-operations
description: Use for ITOM PostgreSQL isolation, migrations, backup, rollback, and deployment verification.
---

# PostgreSQL Operations

- Read `docs/PLATFORM_EXECUTION_LEDGER.md` before using the experimental Windows cluster. It is a separate loopback listener with separate telemetry and module databases.
- Confirm database identity, role, migration heads, and production separation before writes. Do not copy production data or credentials into experiments.
- Apply the primary and module Alembic chains to their respective databases; test rollback and database-aware backups before a production release.
- Keep credentials and database files out of Git and static hosting. Never print connection URLs or secrets. Do not change production without approval.
- Verify actual database targets: separate session factories do not prove separate databases. Use isolated targets for migration tests; do not restore over production or copy production data into experiments without authorization.
- Agree recovery-point and recovery-time objectives with the owner, select a database-aware backup method, and verify restores in an approved isolated environment. A backup file or a ready endpoint alone is not proof of recovery; see [PostgreSQL backup guidance](https://www.postgresql.org/docs/18/backup.html).
- For schema changes, check both supported database paths, migration compatibility, and rollback/data-loss risks. Prefer backward-compatible staged migrations where mixed versions may run; do not introduce new infrastructure without approval.