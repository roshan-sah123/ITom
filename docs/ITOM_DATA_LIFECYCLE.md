# ITOM and digital workspace data lifecycle

This guide explains how the current ITOM portal collects source data, stores
inventory, and presents operational and digital workspace information. It is
based on the repository implementation, not a verification of any particular
deployment or live source.

## 1. Architecture and terminology

```text
Microsoft Intune                 SolarWinds Orion
Microsoft Graph                  SWIS v3, read-only SWQL
       |                                |
       +----------- source adapters ----+
                        |
       Bronze: raw responses in process memory
                        |
       Silver: validate and normalize source records
                        |
       Reconcile source identities and current inventory
                        |
       PostgreSQL or configured SQLite database
          | inventory, history, sync runs, observations |
                        |
       Gold: database-backed summaries and scorecards
                        |
       FastAPI /api/v1 -> React portal
```

**Bronze, Silver and Gold are conceptual descriptions in this guide**, not
names of implemented data-lake layers or separate schemas. The normal live
path does not persist a complete raw Bronze payload or an independent Silver
dataset. It fetches responses into memory, normalizes them, and writes current
inventory and selected history to the configured database. Gold calculations
are principally database-backed queries and application services; some
location observations are persisted. PostgreSQL is used only when configured;
the application configuration defaults to local SQLite.

In this repository, the React **Digital Workspace** page is labelled “Digital
employee experience” and presents Intune managed-device posture, OS and
storage information. Do not infer a separate DEX agent, experience-score
collector, or user-experience telemetry pipeline from that label. Those
integrations have not been verified in this implementation.

Key terms:

- **CI:** configuration item, an inventory record such as a managed endpoint
  or a SolarWinds node.
- **Snapshot:** the set of records returned for a source during one sync.
- **Source identity:** `(source_system, source_id)`, the key used to recognize
  the same source record in subsequent syncs.
- **Freshness:** how recently ingestion succeeded, separate from when an
  individual endpoint last checked in to Intune.

Implementation entry points: [source adapters](../app/services/telemetry_sources.py),
[sync service](../app/services/sync_service.py), and
[architecture](ARCHITECTURE.md).

## 2. Sources, authentication and extraction

### Microsoft Intune through Microsoft Graph

**Purpose and input.** Collect the managed-device inventory and attributes
reported by Intune. The client uses runtime configuration for the Entra tenant
ID, application client ID and client secret. The application registration must
be granted the Graph access required for managed-device reads; the exact
tenant permissions and admin consent are deployment-specific and should be
verified with the tenant administrator.

**Workflow.**

1. The [Graph client](../src/sync/graph_client.py) obtains an OAuth 2.0
   client-credentials token from Microsoft Entra using the Graph `.default`
   scope. It caches the token in memory until shortly before expiry.
2. It requests `GET /v1.0/deviceManagement/managedDevices` with `$select`
   for fields including ID, device name, operating system, compliance,
   manufacturer, model, serial number, user, storage and last check-in.
3. It follows Graph's `@odata.nextLink` until there are no more pages. The
   implementation requests `$top=999` by default but Graph controls actual
   page contents. Next links must be HTTPS Graph URLs and must not repeat.
4. On a 401 it refreshes the token and retries that request once. The HTTP
   adapter also retries configured transient errors.

**Output and connection.** A list of source device dictionaries is handed to
`IntuneSource` for validation and normalization. Normal scheduled collection
does not pass a device limit. An explicitly limited extraction is not marked
as a complete snapshot and therefore cannot authorize retirement.

Example Graph record, with invented values and selected fields:

```json
{
  "id": "device-001",
  "deviceName": "LAPTOP-001",
  "operatingSystem": "Windows",
  "osVersion": "11.0",
  "complianceState": "compliant",
  "manufacturer": "Dell Inc.",
  "model": "Latitude",
  "serialNumber": "EXAMPLE-001",
  "userPrincipalName": "user@example.com",
  "managedDeviceOwnerType": "company",
  "totalStorageSpaceInBytes": 256000000000,
  "freeStorageSpaceInBytes": 96000000000,
  "lastSyncDateTime": "2026-12-13T06:00:00Z"
}
```

### SolarWinds through SWIS

**Purpose and input.** Collect monitored nodes and source-owned groups and
memberships. Runtime configuration supplies the SWIS host, port, username and
password. The [SWIS client](../src/sync/solarwinds_client.py) uses HTTP Basic
authentication over HTTPS, configured proxy behavior and TLS verification.
Keep TLS verification enabled and use a trusted certificate.

**Workflow.**

1. The client permits **GET requests and validated SELECT-only SWQL**; it
   rejects write methods and mutating queries.
2. It reads nodes from `Orion.Nodes`, including custom properties, and reads
   groups and memberships from `Orion.Container` and
   `Orion.ContainerMembers`.
3. For each query it gets a count, requests ordered pages of up to 500 using
   `WITH ROWS`, verifies page sizes and increasing keys, and checks the count
   again. Failure of these checks rejects the snapshot. Count and ordering
   checks detect many changes during collection but do not prove a
   transactionally frozen source snapshot.
4. The adapter validates node identities and the group/membership snapshot.
   Node and group inventory are ingested together for a successful run.

**Output and connection.** Normalized node CIs and a validated group snapshot
pass to the sync service. For example, an Orion node with `NodeID=42`,
`Caption="SERVER-42"`, `Status=1`, `CPULoad=40` and
`PercentMemoryUsed=60` becomes source ID `SW-NODE-42`, status `Up`, and
health `High`.

## 3. Bronze: raw ingestion

**Purpose.** Receive the source's response without pretending that both
products use the same schema.

**Input and workflow.** Graph JSON pages and SWIS query results are collected
by their respective clients in process memory. Network and authentication
errors are propagated to the sync service. The live adapter is the normal
path; explicit fixture and export utilities exist for testing or offline use,
but are not an automatic fallback for a source outage.

**Output and connection.** Raw dictionaries enter the Silver adapter. Selected
source fields survive in the normalized CI or its `attributes`; the entire
raw response is not a durable replay archive. If a failure requires replay,
the normal approach is a new source extraction. The raw Intune JSON above is
an example of this stage, not proof that such a file is stored.

## 4. Silver: cleaning, validation and normalization

**Purpose.** Convert heterogeneous source records to a consistent CI shape
while preserving source identity and relevant evidence.

**Workflow and output.** The
[normalizers](../app/services/telemetry_sources.py) map fields, classify
operating systems and vendors, and retain selected source-specific attributes.
The live source snapshot must be a non-empty list of objects with unique,
non-empty normalized identifiers. An invalid record or duplicate identifier
fails the source snapshot rather than silently accepting a partial fleet.
Consequently, a genuinely empty source is currently treated as a failed
extraction, not as authorization to retire every record.

For the example endpoint, a simplified normalized CI is:

```json
{
  "external_id": "device-001",
  "name": "LAPTOP-001",
  "ci_type": "Windows",
  "status": "Compliant",
  "health_tier": "High",
  "vendor": "Dell",
  "model": "Latitude",
  "serial_number": "EXAMPLE-001",
  "operating_system": "Windows 11.0",
  "attributes": {
    "user_principal_name": "user@example.com",
    "managed_device_owner_type": "company",
    "total_storage_bytes": 256000000000,
    "free_storage_bytes": 96000000000,
    "raw_compliance_state": "compliant",
    "raw_manufacturer": "Dell Inc.",
    "os_version": "11.0",
    "last_sync_date_time": "2026-12-13T06:00:00Z"
  }
}
```

This is an illustrative subset; the normalizer also emits other fields.
Intune `Compliant` maps to `High`, `NonCompliant` to `Low`, and other states
to `Medium`. SolarWinds health combines operational status with observed CPU
and memory thresholds. Missing measurements are not proof of healthy
resources; use the coverage-aware metrics in
[decision metrics](DECISION_METRICS.md).

## 5. Asset reconciliation

**Purpose.** Keep a current inventory without creating a new CI on every poll
or deleting records on incomplete source responses.

**Input and workflow.** For each normalized item, the sync service looks up
the source system and source ID. A new key creates a CI; an existing key
updates the record and `last_sync_time`. Location rules can assign a
canonical reporting location while retaining source evidence and resolution
state. See [inventory locations](INVENTORY_LOCATIONS.md).

After a **validated, complete** source snapshot, previously active records
from that source which were not seen are soft-retired (`is_active=false`,
`retired_at` set) and get a retirement history event. A later sighting can
reactivate the record. Normal inventory reads exclude retired CIs. Failed,
empty, invalid, or explicitly limited snapshots do not authorize retirement.

**Important boundary:** this is *within-source* reconciliation. The unique
constraint is `(source_system, source_id)`. An Intune endpoint and a
SolarWinds node with the same name or serial are not automatically proven to
be the same physical asset. Combined counts are source-record counts unless
an independently verified identity mapping is available.

## 6. PostgreSQL: persistence, UPSERT behavior and history

**Purpose.** Store the latest inventory, auditable sync outcomes and selected
historical observations for subsequent API reads.

**Workflow.** SQLAlchemy uses the configured `DATABASE_URL`; PostgreSQL
deployments use its async driver and Alembic migrations. SQLite is supported
for explicitly configured local/test use, with no automatic fallback between
database engines. See [database setup](../app/core/database.py) and
[deployment](DEPLOYMENT.md).

The ingestion has **UPSERT behavior**, but the current implementation
looks up the source key and then inserts or updates ORM objects; it is not
documented as a single PostgreSQL `INSERT ... ON CONFLICT` statement. The
unique constraint is a final identity guard. A SHA-256 hash of
`status:health_tier` detects operational-state changes:

- New records get an initial history row.
- A changed status or health tier gets a transition row with previous values.
- Inventory attributes can update even when the status hash does not change.
- CPU or RAM changes alone do not create a CI status-history row.

The source's ingestion, retirement, successful audit and location observations
are grouped in a database savepoint. Source outcomes are committed by the
enclosing sync transaction. A failure inside the source unit rolls back its
inventory changes and records a failed outcome; source runs are tracked
separately. This history is **not** a continuous time series of every
measurement.

### Main database structures

The following is a logical summary, not executable migration DDL. Actual
columns, indexes and constraints are defined by the models and migrations.
UUIDs and JSON use PostgreSQL UUID and JSONB variants where applicable.

| Table | Key fields | Purpose |
|---|---|---|
| `configuration_items` | `id` UUID PK; `source_system`, `source_id` unique; `name`, `ci_type`, `status`, `health_tier`, `attributes`, `is_active`, `last_sync_time` | Current per-source inventory and provenance |
| `ci_status_history` | `id` PK; `ci_id` FK; status, previous status, health, recorded time, changed attributes | Initial, transition and retirement events |
| `sync_runs` | `id` PK; source, status, timestamps, duration and record counts | Per-source execution audit |
| `sync_error_logs` | `id` PK; `sync_run_id` FK; error code, safe message and context | Failure diagnostics |
| `ci_relationships` | `id` PK; source and target CI FKs; relationship type | Explicit directed relationships; not automatic cross-source identity matching |
| `solarwinds_groups`, `solarwinds_group_members` | Source group and member keys; optional CI/group links | Validated SolarWinds hierarchy and memberships |
| `locations`, `location_mapping_rules` | Location IDs, source keys, review state and revision | Canonical reporting locations and mapping evidence |
| `location_score_snapshots`, `geographic_score_snapshots`, `geographic_score_inventory` | Location, sync-run and snapshot references | Selected persisted location observations and inventory evidence |

See [CI models](../app/models/ci.py), [history](../app/models/history.py),
[sync models](../app/models/sync.py), and [location models](../app/models/location.py).
Restrict access to source attributes, user identifiers, run diagnostics and
database backups according to deployment policy.

## 7. Gold: consolidation and analytics

**Purpose and input.** Turn active persisted source records and recorded
observations into understandable, source-backed metrics.

**Workflow and output.** The
[summary repository](../app/repositories/summary_repository.py) calculates
source summaries from stored inventory. Examples include:

- Intune compliance counts and OS, ownership and storage distributions. A
  compliance rate uses confirmed compliant records over the defined active
  managed-device population.
- SolarWinds node status, health and resource-pressure evidence. Missing or
  invalid readings are not treated as zero.
- CMDB and location views that group source records and expose freshness,
  coverage or observation context where supported.

For the single illustrative Intune device above, if it is the only active
endpoint, a compliant count of 1 over a population of 1 yields 100%.
This is a hypothetical calculation, not a current fleet total. Combined
location views do not prove that records across sources represent distinct
physical assets, and independently read source snapshots need not be
transactionally simultaneous.

Gold is not necessarily a separate persisted table or a materialized data
warehouse. Summary results may be cached and are invalidated for successfully
ingested sources. Consult [decision metrics](DECISION_METRICS.md) and
[location scorecards](LOCATION_SCORECARDS.md) for precise denominators,
coverage and score policies.

## 8. FastAPI and React

**FastAPI purpose and workflow.** Browser requests reach `app.main:app`;
versioned endpoints use services and repositories to read the database and
serialize JSON. They do not normally initiate Graph or SWIS extraction.

| Endpoint | Output/use |
|---|---|
| `GET /api/v1/intune/summary` | Stored Intune posture and distributions |
| `GET /api/v1/intune/devices?page=1&page_size=25` | Filtered, paginated endpoint inventory |
| `GET /api/v1/solarwinds/summary` | Stored SolarWinds operational summary |
| `GET /api/v1/solarwinds/nodes?page=1&page_size=25` | Filtered node inventory |
| `GET /api/v1/cmdb/cis/{ci_id}/history` | Recorded CI events, not every poll |
| `GET /api/v1/system/freshness` | Per-source last-success freshness |
| `GET /api/v1/sync/runs` | Execution history |

Inventory pagination is distinct from source pagination. Supported inventory
page sizes are 10, 25, 50 and 100; filtering precedes totals and pagination.
The response includes `items`, `total`, `page`, `page_size`, `total_pages`,
`has_next` and `has_prev`. Consult the running `/docs` or `/openapi.json` for
exact route contracts and [API contracts](API_CONTRACTS.md) for error states.

**React purpose and workflow.** The current React client in
[frontend-revamp](../frontend-revamp/) calls `/api/v1` by default, loads
summary and freshness routes independently, and renders available data,
loading and failure states. Its inventory views request paginated lists.
Request failures are not replaced with invented source data. The build output
is served from `frontend/`; opening or refreshing a view reads the stored
snapshot rather than directly polling source systems.

## 9. Scheduling, incremental sync and resilience

### Scheduling and concurrency

APScheduler starts with the FastAPI process when `SCHEDULER_ENABLED=true`
(the configuration default). `SYNC_INTERVAL_SECONDS` defaults to 600.
The job runs `ALL` sources, allows one scheduler instance of that job per
process, coalesces missed executions, and has a 60-second misfire grace
period. The scheduler only runs while its hosting process is running. Check
`GET /api/v1/sync/scheduler` for that process's state and next run.

`POST /api/v1/sync/trigger?source_system=INTUNE` queues a background run and
returns HTTP 202 **before** it finishes; inspect run status afterward. Protect
this endpoint at the deployment boundary. The sync service additionally uses
a nonblocking PostgreSQL transaction-scoped advisory lock. If held, another
sync is skipped; the lock releases on commit or rollback. The SQLite fallback
guard is process-local, so local SQLite deployments should operate a single
ingestion process. See [sync strategy](SYNC_STRATEGY.md).

### Full snapshots versus incremental updates

The normal source collectors fetch a **full snapshot** each cycle. No Graph
delta token, source watermark or incremental SWIS query is established by
the current ingestion path. Local processing is incremental in the limited
sense that existing records are updated and status-history writes depend on
the state hash. Do not confuse that with incremental extraction or assume
the history can reconstruct every source field at every poll.

### Retries, errors and deadlocks

| Condition | Current handling |
|---|---|
| Graph transient HTTP 429, 500, 502, 503 or 504 | Requests retry adapter: up to 3 retries by default, with backoff; Graph 401 has a separate one-time token refresh and retry |
| SWIS transient HTTP 500, 502, 503 or 504 | Requests retry adapter: up to 3 retries with backoff |
| Source authentication, network, malformed page, invalid identity or incomplete snapshot | Source fails; no successful freshness advancement or retirement for that failed source |
| One source fails in an `ALL` run | Each source has its own outcome; overall result can be `PARTIAL` |
| Database/write or derived-observation error | The source savepoint rolls back its ingestion unit; an outer pipeline failure rolls back the outer transaction and is recorded if the database permits it |
| Sync lock already held | The new run returns `SKIPPED` rather than waiting on that advisory lock |
| PostgreSQL deadlock or serialization error | No dedicated automatic database deadlock retry was found in the sync path. Treat as a failed run, inspect restricted server logs and database diagnostics, resolve the contention, and rerun through an authorized operator workflow. The advisory lock reduces competing ITOM syncs but does not prevent deadlocks with unrelated transactions |

The default client request timeout is 30 seconds; retries can make total
elapsed time longer. A successful response or a recent existing snapshot is
not proof that the latest attempt succeeded. Run details and restricted
backend logs are the appropriate diagnostic sources; do not expose secrets
or private source diagnostics in public reports.

## 10. Monitoring and stale-data detection

1. Check `/healthz` for process liveness and `/ready` for database and
   migration readiness. Neither establishes that the source data is fresh.
2. Check `/api/v1/sync/scheduler`, `/api/v1/sync/status`, and
   `/api/v1/sync/runs/latest?source_system=INTUNE` or `SOLARWINDS`.
   Compare latest attempt status, duration and extracted, normalized,
   rejected, persisted, updated and retired counts.
3. Check `/api/v1/system/freshness`. For each source, freshness is based on
   the latest successful `sync_runs.completed_at`. With the default cadence,
   the window is `max(900, 600 * 2.5) = 1500` seconds: an age at or below
   the window is `FRESH`, an older success is `STALE`, and no known success
   is `UNKNOWN`. Overall status is the worst source state, with `UNKNOWN`
   taking precedence over `STALE`. The report also includes latest attempt
   status when available. Legacy successful `ALL` runs are considered for
   both sources.
4. Inspect the Intune `last_sync_date_time` separately: it is the source
   device's check-in time, not the ITOM sync completion time. A successful
   ingestion may contain an endpoint that has not checked in recently.
5. Reconcile source counts against the appropriate latest successful run and
   active rows. Investigate differences rather than comparing against old
   hardcoded fleet totals.

The read-only extraction check below contacts Microsoft Graph but does not
write CI records or sync runs. It can expose device-identifying data in its
console output, so use an authorized, private terminal:

```powershell
python scripts\run_live_sync.py --source intune --dry-run
```

The corresponding command without `--dry-run` **writes** the configured
database and may retire missing records; confirm the target, credentials and
authorization before using it. Never print environment secrets.

## 11. Complete example: one managed laptop

The following is illustrative, not a claim about a real deployment.

1. At 06:00 UTC, `LAPTOP-001` reports a check-in to Intune. Graph has the
   sample raw record in section 2.
2. At 06:10 UTC, a scheduled run acquires the sync lock, obtains a Graph
   token, fetches every page and validates the complete snapshot.
3. The adapter converts `compliant` to `Compliant` / `High` and emits the
   normalized record in section 4, preserving the source ID, user and
   source check-in time.
4. On first sighting, the database inserts an `INTUNE` CI and an initial
   history event. The successful run records counts and completion time.
5. At a later sync, the same source ID returns as `noncompliant`. The CI is
   updated to `NonCompliant` / `Low`, and a transition history row records
   the previous status and health. If only its user or model changes, the
   CI can update without a status-history event.
6. The Intune summary and inventory APIs read the persisted CI. React shows
   the source-backed posture, while freshness indicates when ITOM last
   successfully ingested Intune. The 06:00 device check-in remains a
   separate timestamp.
7. If a later Graph request fails halfway through pagination, that run fails:
   the previously committed CI remains available, its successful freshness
   does not advance, and the partial result cannot retire it. The data can
   subsequently become stale.
8. If a later **complete valid** snapshot no longer contains this device,
   the CI is soft-retired and excluded from normal active inventory. If it
   returns in a subsequent valid snapshot, the source key allows the
   existing record to be reactivated.

## 12. Verification boundaries and further reading

- Configuration defaults do not prove the live scheduler, PostgreSQL,
  permissions, source connectivity, or current freshness of a deployment.
- Examples are synthetic. No live sync or database mutation is required to
  understand this guide.
- A dedicated raw archive, cross-source identity resolution, source delta
  extraction, durable dead-letter queue and automatic deadlock retry are
  **not established by the current path**. Treat any deployment-specific
  additions as unverified until their implementation and operation are
  checked.

Continue with [data flow](DATA_FLOW.md), [sync strategy](SYNC_STRATEGY.md),
[API contracts](API_CONTRACTS.md), [decision metrics](DECISION_METRICS.md),
and [troubleshooting](TROUBLESHOOTING.md).
