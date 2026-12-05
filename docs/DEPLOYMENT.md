# Deployment

## Optional Zscaler Client Connector inventory

The ZSCALER source targets the default commercial OneAPI `getDevices` listing,
not the legacy ZIA API. Configure `ZCC_VANITY_DOMAIN` (the single ZIdentity
tenant label), `ZCC_CLIENT_ID`, `ZCC_CLIENT_SECRET`, and `ZCC_ENABLED=true`
only in an approved collector environment. Use a Client Connector read-only role.
Before scheduling, run `python scripts/run_live_sync.py --source zscaler --dry-run`
and verify the device count against the enrolled-device console at the same scope.
The adapter expects JSON array pages and requests an explicit terminal empty
page even after a short page. Validate that behavior for the tenant before
authorizing retirement. A first empty page, malformed row, repeated UDID or
failed page fails the run. Registration state is stored as evidence rather
than inferred agent health. Disable the flag to stop future extraction.
The 8081 experimental launcher keeps this connector off. See the vendor's
[device operations](https://github.com/zscaler/zscaler-sdk-python/blob/master/zscaler/zcc/devices.py).

## Optional CrowdStrike Falcon US-2 collector

The collector authenticates to the fixed US-2 HTTPS endpoint and reads
visible hosts with the [Falcon Hosts](https://developer.crowdstrike.com/api-reference/collections/hosts/)
combined listing. Configure `FALCON_ENABLED`, `FALCON_CLIENT_ID` and
`FALCON_CLIENT_SECRET` in the approved collector environment, using a rotated
Hosts: Read registration. Keep scheduling off during initial verification.
Run `python scripts/run_live_sync.py --source crowdstrike --dry-run` against
that environment, then compare the count with visible hosts in Falcon.
It requires a nonzero, stable pagination total, unique device IDs and a
valid continuation until the total is reached. A partial response, throttling,
or failed authentication fails the run; the next scheduled cycle can retry.
Enabled ALL cycles use the existing audited CMDB ingestion path. No migration
is needed. Disable the flag to stop collection without deleting history.
The isolated 8081 launcher does not inherit these credentials.

## Optional Ivanti Neurons inventory source

The reconciliation view does not require Ivanti to be enabled. It shows hostnames
from each verified feed and identifies gaps in other verified feeds. Unavailable
feeds are marked unknown and keep the four-source coverage percentage unavailable.
Persisted stale snapshots remain visible and are explicitly labeled stale. A failed
refresh advances neither retirement nor freshness; it does not erase the prior
successful snapshot. Stale snapshots are never scored as fresh coverage evidence.

The main loopback portal exposes the automated-only reconciliation view at
`http://127.0.0.1:8081/#dex-reconciliation` (Digital Workspace → Endpoint
reconciliation). Digital Workspace displays reconciliation KPIs, the source
matrix and managed endpoint details together without a view switch. Opening DEX reads
the current database; it neither starts a collector nor changes source access.
DEX KPI cards show observed normalized hostnames from available sources, but
withhold all-four, source-only, and coverage percentage until every source is
available. A zero denominator has no percentage.

Ivanti uses the existing locked sync runner, CMDB, per-source run audit and
freshness endpoint; no schema migration is required. The source is off by
default and the isolated 8081 launcher explicitly disables it. Do not copy
production credentials or enable ingestion in that launcher.

In an approved ingestion environment, provision `IVANTI_HOST` (registered
tenant hostname under `ivanticloud.com`, not a URL), `IVANTI_TENANT_ID`,
`IVANTI_CLIENT_ID`, and `IVANTI_CLIENT_SECRET` through runtime configuration.
`IVANTI_ENABLED=true` adds IVANTI to enabled ALL runs. Before allowing scheduled
runs, keep the scheduler off, verify the DB destination and use
`python scripts/run_live_sync.py --source ivanti --dry-run` with an authorized
test registration. Compare the returned count with Neurons at the same scope.
Then use the same runner without `--dry-run` only for an approved write.
Disabling `IVANTI_ENABLED` stops further extraction without deleting stored CIs.

The adapter targets the Neurons [inventory devices API](https://docs.ivanti.com/neurons-api/devices).
It requires a JSON token response with `access_token`, a nonempty dataset with
`@odata.count`, unique `DiscoveryId` values, and complete same-origin device
pagination. Unsupported tenant responses fail closed rather than retiring CIs.
Discovery does not establish a healthy agent. Tenant verification is still
required before enabling ingestion.

The supported runtime is `app.main:app`. It serves `frontend/` and the database-backed API on one listener. The former file-based HTTP daemon and its remote deployment script have been retired.

For the isolated Windows 8081 experiment, independent PostgreSQL databases, and production release gates, see [the platform execution ledger](PLATFORM_EXECUTION_LEDGER.md). Do not use the historical staging procedures below as authorization to copy production data or restart production.

To schedule Intune collection into the isolated 8081 database without enabling
the experimental API scheduler, run
`scripts\run_experimental_intune_collector.ps1 -CheckOnly` first. The collector
reads the production Graph credential only at runtime, selects the experimental
database from the separate environment file, and exits after one audited sync.
Schedule that one-shot script externally; do not copy Graph secrets into the
experimental environment or task command line.

On 2026-11-27, both production readiness endpoints reported PostgreSQL; the
inspected production configuration targeted the same PostgreSQL database for
telemetry and modules. Verify the running configuration before operating on any
database. The historical SQLite cutover notes below are not current configuration.

## Historical UI revamp deployment handoff

### Server-wide production module storage

At the time of this historical cutover, the Windows production module database was
`C:\ProgramData\ITOM\data\modules.db`, outside the deployment user's profile.
The production environment then used:

```dotenv
DATABASE_URL_2='sqlite+aiosqlite:///C:\ProgramData\ITOM\data\modules.db'
```

This is a deployment-specific absolute path, not a change to the portable
application default. Local preview databases and the primary PostgreSQL
`DATABASE_URL` remain unchanged. Older paths in the historical cutover notes
below describe the previous module-storage location.

For the cutover, production was stopped gracefully before a SQLite backup-API
copy, preventing writes during migration. Integrity checks and all-table
fingerprints verified records, attachment bytes, revisions and review data.
Only `DATABASE_URL_2` changed; the existing scheduled task restarted successfully.
Primary/module readiness, module responses, source summaries, the running
scheduler and FRESH telemetry were verified. The previous profile-local database
is retained for rollback only; it is no longer the production write target.
Do not point two deployments at old/new copies and assume they replicate.

The server-wide directory has restricted inheritable permissions for SYSTEM,
Administrators and the current runtime account, with Administrators owning the
database. Ordinary server users do not receive direct file access: they use the
portal. Grant only the designated runtime/service account access when migrating
the application. Do not grant Everyone access or place SQLite on a network share.

Verified cutover materials are protected under
`C:\ProgramData\ITOM\backups\module-path-migration-20261106`: module snapshot,
private previous runtime configuration and verification fingerprints.
This is a one-time migration backup, not an automatic backup schedule.
Use SQLite database-aware backups for later protection and protect them as
carefully as the live database.

**Account-deletion limitation:** server-wide database storage survives deletion
of the deployment user's profile, but the application, interpreter, runtime
configuration, initial workbooks and login-triggered startup task still depend
on that profile/account. Move those separately to permanent server locations
and a dedicated service account before removing the user. This storage cutover
alone does not make the portal independent of that account.

### Asset rows-per-page expansion

Server, Network and Telecom offer 10, 25, 50, 100, 150 and 200 rows per
page. The asset API maximum is 200; other modules retain their existing limits.
This update changes only pagination and its matching static frontend. No schema,
database restore or record transformation is required. After the controlled
production restart, module table fingerprints and runtime configuration were
unchanged; readiness, existing module reads, scheduler and FRESH telemetry
were verified. Live browser checks confirmed actual 150/200-row results in all
three categories (bounded by available rows). Validation passed: 113 targeted
API tests, 27 frontend tests and the build; asset browser pagination, review,
sticky-header and desktop/mobile flows passed, with a pre-existing intermittent
fixture-seeding conflict passing on targeted rerun.

### View-only attachment preview and Knowledge upload types

Vendor SOP and Knowledge detail dialogs show View without Download. A bundled
PDF.js viewer opens in a new tab; supported Office files convert to PDF on the
local backend. Knowledge new/replacement uploads accept only DOCX, PDF, PPTX,
TXT and MP4/WebM/MOV videos, up to 5 MiB; Excel and other formats are rejected
in the browser and API. Existing stored attachments and metadata edits are
preserved. Vendor's PDF/DOCX/TXT upload options are unchanged.
Server, Network and Telecom table headers remain visible while
scrolling in both normal and full-screen inventory dialogs.

For local development, install a maintained LibreOffice build from the official
Document Foundation distribution, verify the installer signature, and set
`DOCUMENT_PREVIEW_CONVERTER` to the installed console executable (Windows example:
`C:\Program Files\LibreOffice\program\soffice.com`). Leave the setting empty to
disable Office previews; native PDF, text, image and video previews still work.
No cloud viewer or third-party document upload is used.

Run the backend on loopback with **separate local databases** and
`SCHEDULER_ENABLED=false`. Start Vite with `ITOM_MODULE_API_PROXY` pointing to
that backend, not its default production 8080 target. Keep the primary
production API, static assets, scheduled task and source credentials unchanged.
Take SQLite snapshots through the SQLite backup API, not by copying live WAL
database files. Production module rows are never modified for preview tests.

The local Windows installation uses an outbound-block firewall rule named
`ITOM local document preview - block outbound`, scoped only to
`C:\Program Files\LibreOffice\program\soffice.bin`. It does not block the portal
or source ingestion. Do not remove that rule while preview conversion is enabled.
Conversion uses temporary per-document profiles, disables macros and attempts
to disable link updates; these measures are not an OS sandbox. The application
caps conversion concurrency, duration and PDF output size. Keep the converter
patched, deny its outbound access, and use OS-level isolation/resource limits
for stronger protection when processing untrusted files.

See [attachment preview contracts](API_CONTRACTS.md#attachment-previews)
for supported formats and explicit unavailable states. Video codec support
depends on the browser; encrypted or damaged documents may not render.
Removing UI Download controls is not DRM; original download APIs remain available
for compatibility. No database migration is required. Deployment requires the
matching API source, frontend build and `DOCUMENT_PREVIEW_CONVERTER` runtime
setting, followed by a controlled API restart. Back up the previous static entry,
runtime configuration and source before deploying. Preserve database URLs,
source credentials, shared-access settings, TLS/proxy policy and scheduler.
Verify readiness, module reads, main telemetry summaries, source freshness and
scheduler status after restarting. Roll back source/config/static entry, not the
live database, if application verification fails.

The verified build is deployed on production 8080 and the configured shared
HTTPS portal. Validation: 168 targeted API tests, 27 frontend tests, the
TypeScript/Vite build and 50 browser journeys passed. Live checks confirmed
Excel rejection, allowed-extension validation without creating records, View-only
Vendor details, existing PDF/DOCX rendering and frozen headers in all three
inventories. Module table fingerprints, including attachment bytes, match the
pre-deployment snapshot. Primary source settings and database URLs were
preserved; readiness, telemetry summaries, FRESH status and the enabled/running
scheduler were verified after the controlled restart. Shared HTTPS entry,
viewer chunk and PDF worker were verified with system TLS trust.

### Previous production attachment details copy update

Only the Vendor SOP and Knowledge file warning sentences were removed from
the open-details dialogs. The matching static assets were deployed atomically
with a private previous-entry backup. Production remains download-only: the
localhost-only new-tab View feature is not included in this release. No API
restart, runtime configuration, upload policy or database change was made.
The frontend TypeScript/Vite build passed, production readiness returned 200,
and the production API listener process remained unchanged. Edge verified both
workspaces; no records were available for a populated-details live check.

### Previous Knowledge opaque file upload update (superseded)

Knowledge Centre accepts any non-empty file type, with or without an extension,
as an opaque download-only attachment. No extension, declared MIME or file
contents are inspected or malware-scanned. The 5 MiB file and 7 MiB request
limits, safe filename checks, strict base64 validation, admin-key enforcement,
revisions and atomic file storage remain. All downloads use
`application/octet-stream` with attachment, no-store, nosniff and sandbox CSP;
the UI does not preview files. Treat all files as untrusted and scan them with
approved endpoint protection before opening.

The matching UI and backend are deployed on port 8080 and the HTTPS portal using
the existing startup task. No database migration or runtime configuration
changed. Regression tests cover arbitrary extensions/MIME, opaque bytes,
download headers and preserved size/admin controls: 145 API tests, 25 frontend
tests, the TypeScript/Vite build and 10 browser journeys passed. Live HTTPS
validation accepted synthetic XLSX, EXE and extensionless uploads through the
file checks, then returned 404 for a nonexistent target without saving records.
Live Edge verified an arbitrary-extension file selection and the warning text;
the form was not submitted. Readiness/module routes and source summaries returned
200, and telemetry remained FRESH.
The matching frontend and backend are deployed on 8080 and the HTTPS portal,
using the existing startup task after a private previous-source/static-entry
backup and verified SQLite snapshot. No database migration or runtime
configuration changed. Validation passed: 142 API tests, 25 frontend tests,
the TypeScript/Vite build and 12 Knowledge/Vendor browser journeys.
Live HTTPS nonexistent-record edit probes passed PDF/DOCX/TXT validation and
returned 404 without saving anything. Edge verified the live Add content form;
there were no current Knowledge records for an existing-file live download
check. Isolated tests cover download bytes, headers and preserved media MIME.
Readiness, module reads and both telemetry summaries returned 200, with
telemetry FRESH after restart.

### Vendor SOP attachment compatibility update

The approved relaxation is deployed on 8080 and the HTTPS portal: PDF, DOCX and
TXT SOPs are accepted as opaque download-only attachments up to 10 MiB. Internal
content checks do not reject links, PDF object streams, encryption or text
encodings; the portal does not scan or preview them. Downloads must be treated
as untrusted and checked with approved endpoint protection before opening.
Filename/extension, base64, file/request-size limits, screenshot checks and
admin-key guards remain enforced. That Vendor-only deployment left Knowledge
and Assets validation unchanged; Knowledge's subsequent update is documented above.

The matching UI and Vendor backend were deployed using the existing startup
task, with a private previous-source/static-entry backup and verified module
snapshot. No runtime configuration or database migration changed. Live HTTPS
nonexistent-record edit probes passed PDF/DOCX/TXT attachment validation and
returned 404 without saving records; readiness and both source summaries
returned 200 and telemetry remained FRESH. Isolated browser journeys cover
upload/save/download for each type, screenshots and existing asset dialogs.

### Asset dialog UI deployment (8080 and 5173)

The current React preview places Vendor Management before Automations.
Server, Network and Telecom inventory dialogs have top-right fullscreen/restore
and close controls; fullscreen expands within the browser viewport and preserves
search, pagination and loaded records. Escape still closes the inventory.
The explanatory workbook/reviewer paragraph is removed from the dialog header;
source provenance and admin/reviewer requirements are unchanged.

After preview approval, only the matching CSS/JS and HTML entry point were
deployed to 8080. Existing assets and a private copy of the previous entry point
were retained for rollback. The API process was not restarted; backend source,
runtime configuration, database schemas and ingestion settings were unchanged.
The new assets are `index-zCH6sAQl.js` and `index-C77Zs5vD.css`.

The TypeScript/build check and three isolated asset browser journeys passed,
including desktop/mobile sizing, nested admin dialogs and Escape closing.
Live Edge checks passed on both localhost:8080 and the HTTPS portal for navigation
order, all three persisted inventories, top-right close, fullscreen/restore and
paragraph removal without changing records. Both readiness endpoints, source
summaries and module read smoke checks returned 200.

For future previews, build into an isolated output and run
`tests/browser/test_asset_reviews.py --run-browser`; do not write into the live
`frontend/` directory merely to test changes.

### Deploying this branch on another server

Use `feature/itom-main-preview`, which contains the latest-main integration,
separate module storage, current access policy and matching built `frontend/`.
Keep the server's existing PostgreSQL `DATABASE_URL`, source credentials,
proxy/TLS settings, scheduler configuration and `CMDB_INVENTORY_ADMIN_TOKEN`.
Configure these additional values privately:

```dotenv
DATABASE_URL_2=sqlite+aiosqlite:///./data/modules.db
MODULE_SHARED_ORIGIN=https://itom.coforge.com
MODULE_NETWORK_ACCESS=true
```

Network mode needs no `MODULE_SHARED_ACCESS_KEY`. It allows reads, downloads and
additions without login only on the configured portal origin; Edit, Delete and
Validate still require the existing admin key. The corporate gateway/firewall
must restrict portal reachability. Do not expose this mode to the public internet.

In an approved deployment window, back up both databases and the running
environment/frontend. Install `requirements.txt` in the server's own virtual
environment, then run both migration commands from the checkout:

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic -c alembic-modules.ini upgrade head
```

The first uses the existing primary migration chain; the second initializes only
the separate module database. Already-current schemas need no additional upgrade.
Privately transfer a database-aware snapshot of `data/modules.db` to retain
existing module content and attachments; a fresh database starts without these
submissions. Workbooks must be supplied separately to `ASSET_INVENTORY_DIR`
for any categories not yet initialized. Neither databases nor workbooks are in Git.
Do not overwrite a live database or copy only a SQLite file while its WAL is active.

To reconcile an already-seeded inventory with newer operator workbooks, run
`scripts/import_asset_workbooks.py` with `--server/--network/--telecom` paths and
their `--*-sheet` names. It is a dry run unless `--apply` is given, and writes a
JSON report under `logs/`. Matched records (server host name; network serial
number confirmed by host name/IP, or host name/IP with compatible identifiers;
telecom circuit ID) only gain values for empty cells. Existing values, edits and
operator-deleted assets are preserved, and ambiguous rows are reported, not
written. New columns are appended for all records and unmatched assets are added.
The script applies all categories in a single transaction with a revision check,
so it is safe to rerun. Back up the asset tables before running `--apply`.
`--portal-export <file.json>` instead imports an Assets Analytics JSON export
(server, network and telecom records plus `admin_cost_center_reference`).
Network rows match by S.N confirmed by host name, IP, model, site and a
compatible serial. Cell reviews are carried over only where the stored value
equals the reviewed value, and a source's verified status is kept while every
populated cell is reviewed. The export's `Validation`, `Validated by` and
`Validated on` data columns become `WORKBOOK VALIDATION`, `WORKBOOK VALIDATED BY`
and `WORKBOOK VALIDATED ON`. The cost-center reference is stored as standalone
rows (`cost_center` category) and is never assigned to devices.
`--replace server --sheet-export <file.json>` makes one category hold exactly the
rows of a single-sheet JSON export: records match by host name, take the source
values verbatim (blank source cells become empty), and records absent from the
source are retired (soft-deleted with a `workbook-retire` audit entry). Rows
without a usable host name are added only when their serial number is unique and
are listed for review. Reviews survive only on unchanged cells; nothing is
marked verified. Other categories are untouched.

The checked-in frontend is ready to serve; no Node build is needed unless React
source is changed. Preserve the public Host through the HTTPS reverse proxy
(IIS ARR: `preserveHostHeader=true`, server-level on this installation), then
restart the API using the existing supported launcher/service. Do not run two
schedulers against the same production database. Verify `/ready`,
`/ready/modules`, both source summaries, module reads without a cookie and
admin-key rejection/acceptance before completing cutover.

### Local production cutover completed

The integrated release is now served on loopback port 8080 from this isolated
checkout using its dedicated `.venv`, production `.env` and `data/modules.db`.
The former runtime was Roshan's separate desktop checkout, whose files and
environment were left intact. Its actual production secret, PostgreSQL URL,
source credentials, TLS/proxy policy and scheduler settings were preserved.

Before applying primary revisions 0011-0013, the previous supervisor/backend
were stopped by their verified process IDs. A fresh custom-format PostgreSQL
archive was created and checked. Every one of the 15 pre-existing PostgreSQL
tables had identical row counts and content fingerprints after migration.
Only the five new historical module tables were added.

Both `/ready` and `/ready/modules` and the live telemetry/module API smoke checks
returned 200. The scheduler reports enabled/running with a 600-second interval.
The matching built UI and centered desktop asset dialog were checked on 8080.
Subsequent telemetry changes are expected from the normal live scheduler.

The `ITOM Integrated Portal and Sync` Windows task starts this release at the
current deployment user's login. The former `ITOM Local Portal and Sync` task
is retained disabled, with its XML backed up. Do not enable both. This is an
interactive-login task, not an unattended Windows service or cross-user login
guarantee; preserve this release path and its private runtime files.

Rollback materials are in the private session directory
`production-backup-20261101-223122`: `postgresql-cutover.dump`, original task XML,
actual production environment/frontend and database-aware module snapshots.
For application rollback, stop the integrated supervisor, disable its task and
restore/start the original checkout/task. Do not blindly restore PostgreSQL
over newer live ingestion. The original code expects revision 0010; reconcile
its readiness/schema through an approved rollback plan, rather than stamping
or erasing newly collected telemetry.

The 5173 preview remains separate from production SQLite. Once live, submit
shared production content through 8080; later preview edits do not automatically
replicate into production.

### Earlier preview preparation (historical)

The `feature/itom-ui-revamp` source contains the approved Vendor, Assets and
Knowledge changes. At that earlier preview stage, the running 8080 portal had
not been deployed or restarted; the completed cutover above supersedes that state.
Preview databases, credentials, workbooks and generated preview bundles are not
part of the source handoff.

The local `feature/itom-main-preview` integration merges main's Home, location
analytics and inventory telemetry updates while preserving the three custom
module workspaces. Its 5173 preview uses a separately migrated module backend;
it does not deploy the integration to 8080. Browser verification must set
`ITOM_BROWSER_FRONTEND_DIR` to the matching build for both telemetry and module
journeys, not test old static bundles while serving different source in Vite.

Before cutover, identify the **running service's actual database and environment**,
not merely this checkout's default `.env`. During local preflight, the running
8080 API and the shell-configured SQLite database had different telemetry counts
and schema state. Do not migrate or restart against that unverified default.
Back up the actual production database and frontend, install the updated
requirements, and apply the existing primary migration chain only against the
verified `DATABASE_URL`. Initialize the separate module database as described
below; the primary migration command does not initialize it.
For a populated database without an Alembic version table, reconcile its schema
first; do not blindly stamp head or run the full initial migration chain.

Transfer the private source workbooks separately: the approved chargeback workbook
to `data/asset_inventory/server.xlsx`, plus the existing network and telecom
workbooks. They are intentionally excluded from Git. Already-seeded categories
are not overwritten just by replacing files; any source replacement needs an
explicit backed-up migration. Preview Vendor/Knowledge records are not imported
automatically.

Build the approved frontend source in a release checkout:

```powershell
Set-Location frontend-revamp
npm ci
npm run build
```

This writes the deployable frontend and its matching asset references; do not use
the earlier preview bundles. Configure `CMDB_INVENTORY_ADMIN_TOKEN` privately in
the actual service environment, never in Git. Restart during the approved window
and verify readiness, scheduler state, existing telemetry routes and all three
module workflows. Configure the HTTPS origin and approved access mode described
above. SSO/RBAC is not implemented; operator names remain self-reported.

### Separate module database

Keep Roshan's existing PostgreSQL `DATABASE_URL` unchanged. Configure the three
workspaces separately in the actual API service environment:

```dotenv
DATABASE_URL_2=sqlite+aiosqlite:///./data/modules.db
```

#### Earlier prepared local release (historical)

The isolated integration checkout has a dedicated, ignored `.venv` with the
pinned runtime requirements and an ignored `.env` prepared from the original
checkout. Production mode, loopback host, a generated runtime secret and the
separate `data/modules.db` are configured. The primary database URL, source
credentials, existing TLS/proxy settings, shared module key and 600-second
scheduler settings were preserved; the original checkout's `.env` was not edited.
The release's workbook directory points to the original private workbook folder.
None of these runtime files are part of the Git handoff.

The prepared module database is a verified database-aware copy of the integrated
preview, including uploaded bytes, reviews, audits and deleted-record tombstones.
It is a point-in-time copy, not ongoing replication. Before actual cutover,
reconcile any submissions or edits made subsequently on 5173; do not overwrite
either database without a backup and an explicit transfer.

The Windows launcher was verified using `start_itom_service.bat --help`; its
existing `.venv` preference now selects the provisioned release interpreter.
No launcher or Roshan telemetry business logic changes were needed.
For another checkout or server, create its own `.venv`, restore `requirements.txt`
and securely provision that machine's runtime configuration rather than relying
on global Python or copying executable virtual environments.

Production-configured release verification on a temporary port used PostgreSQL
connections with `default_transaction_read_only=on` and disabled synchronization.
Intune, SolarWinds, CMDB, locations, module routes and the matching static shell
responded successfully. The temporary verifier was stopped afterward.
At this preparation stage, the original 8080 service and PostgreSQL migration
state had not yet been changed.

**Earlier preflight blocker, now resolved by the completed cutover:** the checked
PostgreSQL database was at `0010_geographic_reporting`; this release expects
`0013_knowledge_content`. Its `/ready` correctly returned 503 until the approved,
backed-up primary upgrade was applied. Revisions 0011-0013 only add historical module tables; module runtime
data still uses the separate SQLite database. Do not stamp head or weaken
readiness to hide this mismatch. During an approved deployment window, confirm
the runtime identity/configuration, back up PostgreSQL and both module snapshots,
apply the primary migrations with the release interpreter, and perform the
controlled 8080 cutover. Verify both readiness endpoints and the original
source scheduler afterward. Preparation is not a deployment or authorization
to run the release alongside production with synchronization enabled.

In this historical SQLite example, Vendor, Knowledge (including uploaded file
bytes) and workbook Assets use a shared, server-side SQLite file. If unset, `DATABASE_URL_2` defaults to the
same new filename; an explicitly blank/invalid value is rejected. There is no
single-database fallback. Relative module paths resolve from the repository root,
independently of `SQLITE_DB_PATH`; using the primary SQLite file is rejected.

Run the independent migrations before launching the updated API:

```powershell
.venv\Scripts\python.exe -m alembic -c alembic-modules.ini upgrade head
```

This creates only the five module tables and `module_alembic_version` in the
configured module database. It does not connect to the primary PostgreSQL
database when `DATABASE_URL_2` points to a separate SQLite file; it can also
target PostgreSQL. The separate baseline reuses the frozen
definitions from revisions 0011–0013 without changing the existing primary
migration chain. Historical module tables may remain in a previously migrated
primary database; when the module target is separate, these workspaces do not
read, write or drop those primary tables.
Non-production primary bootstrap now creates telemetry tables only. Module
schemas must be initialized through their migration command in all environments.

Check `/ready` for primary telemetry and `/ready/modules` for module connectivity,
schema and write access. A primary-ready response alone does not establish module
readiness. Module requests return a safe 503 for an unavailable or mismatched
module schema, without switching databases. The scheduler, sync, telemetry and
location routes retain their existing primary sessions and behavior.

**Existing records are not automatically copied.** Before cutover from the old
single-database setup, back up its module data and explicitly transfer the five
tables (including attachments, reviews, audits and tombstones) into the migrated
secondary database, verifying contents and counts before switching. Do not copy
the entire telemetry database, blindly stamp its schema, or reseed over existing
edits. The running preview and production databases are not migrated by this code
change.

Every browser using this API sees the same persisted module data after refresh;
SQLite is on the server, not each user's device. Keep the database on local
persistent storage writable by the service account, not a network share. Use one
API instance for this SQLite deployment; horizontal multi-host deployment needs a
deliberately supported shared datastore rather than independent SQLite files.
Back up both datastores independently using database-aware backups (including
SQLite's committed WAL data), and preserve the module file across deployments.

## Windows local service

Create `.venv`, install `requirements.txt`, and configure `.env` from `.env.example`. Apply schema migrations:

```powershell
.venv\Scripts\python.exe -m alembic upgrade head
.venv\Scripts\python.exe -m alembic -c alembic-modules.ini upgrade head
```

Use the local supervisor:

```cmd
start_itom_service.bat --background
start_itom_service.bat --status
start_itom_service.bat --restart
start_itom_service.bat --stop
```

It binds the portal to `127.0.0.1:8080`. `--open-browser` opens the portal after launch.

### Staging portal (port 8081)

Test changes on a staging portal before promoting them to 8080. From the development checkout, run:

```powershell
.\scripts\start_staging_8081.ps1            # add -RefreshAssets to re-copy the live asset workbooks
```

It serves this checkout on `127.0.0.1:8081` with the scheduler disabled, uses the separate PostgreSQL database `itom_staging` (a copy of `itom_db`), and refuses to start against `itom_db`. Promote to 8080 by deploying the code to the live checkout, applying the same Alembic migrations to `itom_db`, and restarting the live task.

For ten-minute ingestion, set `SCHEDULER_ENABLED=true` and `SYNC_INTERVAL_SECONDS=600` in the runtime environment or `.env`, then restart the backend. Environment variables inherited by an already running process remain authoritative until it is restarted. Verify `/api/v1/sync/scheduler` reports `enabled=true`, `running=true`, `interval_seconds=600` and a future `next_run`; a healthy `/ready` response alone does not confirm ingestion is enabled.

For login startup, use `scripts/register_local_itom_task.ps1`; its `-Status` and `-Remove` switches inspect or remove that task.

### Microsoft Entra ID single sign-on

SSO is off unless `AUTH_ENABLED=true`. When on, the portal shows a Microsoft sign-in screen, the backend validates the Entra ID token (signature, tenant, audience, expiry) and issues an 8-hour HttpOnly `itom_session` cookie, and every `/api/*`, `/docs` and `/openapi.json` request without a valid session returns 401. `/ready` and `/health` stay open for monitoring.

1. Install dependencies in the runtime virtual environment: `pip install -r requirements.txt` (adds PyJWT).
2. Set in the runtime `.env`: `AUTH_ENABLED=true`, `ENTRA_TENANT_ID`, `ENTRA_CLIENT_ID`, and `ENTRA_REDIRECT_URI` (for production `https://itom.coforge.com/oauth2callback`). `SECRET_KEY` must be at least 32 characters.
3. `ENTRA_REDIRECT_URI` must be registered as a **Single-page application** redirect URI on the Entra app. Visitors who open the portal on another address (HTTP or the server IP) are sent to that HTTPS origin before sign-in. Staging uses `http://localhost:8081/oauth2callback`, which must also be registered to test there.
4. Restart the service and sign in at the registered address. To roll back, set `AUTH_ENABLED=false` and restart.

Scripts or reports that call the API directly will receive 401 while SSO is on.

### Local asset inventory workbooks

Place the three read-only source workbooks at `data/asset_inventory/server.xlsx`,
`data/asset_inventory/network.xlsx` and `data/asset_inventory/telecom.xlsx`, or
set `ASSET_INVENTORY_DIR` to another private directory. These files are excluded
from Git and the container build context and are never served from the frontend.
The approved server source is `CHARGEBACK_MASTER_v3.xlsx`, copied byte-for-byte
to the private `server.xlsx` deployment slot. Its `CHARGEBACK MASTER` sheet has
24 columns; use the actual workbook's non-empty records, not a hard-coded count.
Network and telecom retain their existing source workbooks.
The inventory page has no upload control. The module migration baseline adds
independent inventory records, source batches and review audits in `DATABASE_URL_2`. The first
read of each category seeds its selected workbook sheet once; subsequent reads
use the persisted local CMDB, including manual rows and reviewed edits.
The source files and live Graph/SolarWinds CMDB remain untouched. Replacing a
workbook does not overwrite an already initialized category or resurrect deleted
rows. There is deliberately no replace-import endpoint.

Back up the intended database and run migrations only in an approved deployment
window. Do not copy the reference branch's conflicting migration chain or database
bootstrap changes into this branch. CMDB writes require the same portal Origin
and local access or a configured shared module session.
All environments require `CMDB_INVENTORY_ADMIN_TOKEN`, read only from the runtime
environment. No development bypass is allowed: an unset token keeps sensitive
operations locked (503); an incorrect/missing supplied key returns 401 when
configured. The same key protects Edit, Validate and Delete across Vendor,
Knowledge and all three CMDB categories (including cell review). CMDB Add data
requires local access or a shared session, but not the administration key.
The UI holds a supplied token only for the open
inventory dialog, never in browser storage. Configure shared operator sign-in
at the deployment boundary before exposing local administration remotely.

### Shared Knowledge Centre

The module migration baseline stores metadata and uploaded documents/media
in `knowledge_content` in the SQLite database selected by `DATABASE_URL_2`.
Back up that database and apply migrations in the approved deployment window.
The grid/list,
search, validation filters, categories (including Other), add/edit/delete,
reviewer validation, file download and media preview workflows are available.
Uploads are capped at 5 MiB (7 MiB JSON request). Reviewer names are self-reported.
Validation is available only from the library action, not the content editor.
Edit, Validate and Delete always require the same `CMDB_INVENTORY_ADMIN_TOKEN` as CMDB, including in
development. Missing configuration returns 503; an incorrect key returns 401.
The key is held only while the relevant editor/action dialog is open and is never persisted.
Edits reset validation to Pending. Revisions reject stale edits/reviews/deletions.
Files and metadata commit atomically. Deletion clears stored file bytes and keeps
a retry-protection tombstone.

New content and uploaded files save directly to the database on submission;
no browser-copy action is needed or displayed. The portal does not read, publish
or delete reference-branch localStorage/IndexedDB libraries. If older browser-only
content needs migration, arrange an explicit export/migration before clearing
that browser's storage; it is not automatically included in the shared library.
Videos use browser-native playback; unsupported codecs/Office formats need a
compatible downloaded application.

All three module datastores (Vendor, Knowledge, workbook CMDB) are now server-side.
Operators using the same deployed API/database see the same changes after refresh.
Merely assigning `itom.coforge.com` does not deploy this code or share a browser
library: deploy frontend/API, migrate and back up a persistent shared database,
configure the key, and provide an authenticated gateway and approved access policy.
Without shared access configuration, module guards remain local-only.
An isolated preview database is not the production database.

### Interim shared-domain module access (without SSO)

**Current Coforge-network policy:** `MODULE_NETWORK_ACCESS=true` is explicitly
enabled with `MODULE_SHARED_ORIGIN=https://itom.coforge.com`. Anyone who can
reach this configured portal can read, download and add Vendor, Knowledge and
workbook Asset content without entering a shared key. Edit, Delete and Validate
still require the unchanged `CMDB_INVENTORY_ADMIN_TOKEN` on every API mutation.
No access-key dialog or session-lock toolbar is displayed in network mode.
Host and same-origin write guards remain enforced. This flag does not verify
network membership: the IIS gateway/firewall must restrict reachability to the
approved corporate network. Do not enable it on an externally reachable portal.
The API remains loopback-bound; primary telemetry routes/settings are unchanged.
Set `MODULE_NETWORK_ACCESS=false` and restart to restore the shared-session
policy below. The default is false; enabling it requires an explicit HTTPS origin.

Verified the current mode on the actual HTTPS domain without cookies: all three
module reads return 200, Add controls are available, and the existing admin key
is requested by Vendor, Knowledge and Assets edit dialogs in Microsoft Edge.
Unkeyed Vendor/Knowledge Edit, Delete and Validate requests return 401; the
unchanged key passes authorization on nonexistent-record probes (404), without
modifying content. Assets admin checking rejects no key (401) and accepts the
existing key (200). Network-mode isolated tests also prove additions and files
are shared across browsers without login. Validation passed 145 backend/API
tests, 25 frontend tests, nine module browser journeys and the React build.
Primary/module readiness and both source summaries remain available.

Set `MODULE_SHARED_ORIGIN=https://itom.coforge.com` and a high-entropy
`MODULE_SHARED_ACCESS_KEY` in the deployed, ignored runtime environment. Keep
the existing `CMDB_INVENTORY_ADMIN_TOKEN` unchanged and distinct. Build the
current React frontend and restart only the deployed API; no additional database
migration is needed for access sessions.

Each remote browser enters the shared access key once to read, download and add
content in the three modules. The server sets a Secure, HttpOnly, SameSite=Strict
cookie that expires after eight hours. Use **Lock shared modules** to clear this
browser's access, or **Recheck module access** after expiry. Rotate the shared
access key and restart the API to invalidate all sessions. Edit, Delete and
Validate still require the separate existing admin key on each mutation.

The approved HTTPS gateway must preserve the public Host, Origin and cookies,
forward `/api/v1/modules/access` and all module routes to this deployed API, and
restrict unprotected telemetry/manual-sync routes using its existing access
policy. Do not rewrite Host to localhost or trust arbitrary forwarded headers.
Verify both remote session creation and subsequent cookie-bearing requests on
the actual domain. Localhost checks alone do not prove domain deployment.
This interim shared credential is not per-user identity, SSO or RBAC;
operator/reviewer names remain self-reported. Neither key belongs in Git or chat.
Roshan's `DATABASE_URL`, ingestion settings and source API authorization are
unchanged; module records remain in `DATABASE_URL_2`.

The deployed Windows IIS ARR reverse proxy rewrites requests to
`http://127.0.0.1:8080`. ARR Host preservation is server-level on this installation;
the site-only setting was rejected without committing changes. With operator
approval, `system.webServer/proxy` now has `preserveHostHeader=true`. This setting
also applies to future IIS proxy sites. The other current site is stopped.
The previous proxy configuration and release environment/static assets are
backed up privately alongside the release. For gateway rollback, restore the
prior `preserveHostHeader=false` value with IIS configuration tools; this will
again block shared module requests until the public Host is preserved.

Verified on the actual HTTPS domain: session login and logout, Secure/HttpOnly
cookie, Vendor/Knowledge/workbook reads, both readiness endpoints, Intune and
SolarWinds summaries, rejection of the shared access key for administration,
and acceptance of the unchanged administration key. Verification created no
production module records and required no database migration.
Live Microsoft Edge also passed the public key dialog, login, all three module
views, the three Assets tiles, and session locking with TLS verification enabled.
Regression checks passed 145 backend/API tests, 25 frontend data tests and the
React TypeScript/build check. Isolated browser checks passed 28 journeys; one
existing telemetry refresh assertion expects 14 fixture records but receives
15. The same assertion fails against the unchanged pre-update static build;
no Roshan telemetry logic was changed to accommodate it.

### Portal Vendor Management

Vendor Management is an in-portal workspace: submissions, the add/edit form and
the details dialog remain on the portal's current origin. It uses the SQLite
database selected by `DATABASE_URL_2`, with `vendor_submissions` initialized by
the module migration baseline. Install the updated requirements (including
Pillow), back up the intended datastore, and apply
`alembic -c alembic-modules.ini upgrade head` during
an approved deployment window before restarting the API. Do not migrate or
restart a running production portal just to preview this UI.

Vendor reads and writes require local access or the shared module session; writes
also require the same portal Origin. Reviewer names are explicitly self-reported,
not authenticated identities. Submissions start Pending; editing resets review.
Edit, Validate and Delete additionally require the shared CMDB admin key on the
actual API mutation, not just a UI unlock. New submissions remain available
without that key, subject to existing local/origin guards.
Deletion removes the submission from the directory and clears its attachments,
while a tombstone prevents a retry from recreating a deleted submission.
Displayed serials are consecutive active-record ranks in creation order;
database IDs remain unchanged. Search/pagination preserve the global sequence.
SOPs are optional for every method, with PDF/DOCX/TXT limited to 10 MiB.
Vendor SOP content restrictions are relaxed by explicit request: these files
are stored as opaque bytes, not parsed, extracted or scanned. Filenames,
extensions, strict base64, the 10 MiB file limit and 14 MiB request cap remain
enforced. Compressed/encrypted PDFs, linked DOCX documents and non-UTF-8 TXT
attachments are accepted. This does not certify their safety or readability.
SOP downloads use `application/octet-stream`, attachment disposition, `nosniff`,
no-store and sandbox CSP; the portal no longer offers SOP previews. Screenshot
previews and Knowledge Centre validation are unchanged. Scan downloaded files
with approved endpoint protection and open only trusted documents.
Each step supports a validated PNG/JPEG/WebP image up to 1.5 MiB and 16 megapixels.
The complete JSON request is limited to 14 MiB.

The old loopback companion and `data/vendor_management.db` remain independent.
No old records are imported, rewritten or deleted by the new workspace.

### Future SSO / RBAC

The shared key is an interim authorization gate, not user authentication or RBAC.
When SSO is implemented, verify identity and designated-admin permissions
server-side for every sensitive endpoint across these three modules. Hiding
buttons is not sufficient. No SSO/RBAC integration is claimed by this change.
Replacing a seeded workbook inventory is an explicit, backed-up deployment
operation; it must not silently discard existing reviews or edit history.

Vendor, Knowledge and workbook inventory popups are centered in the viewport,
including nested action dialogs and file previews. Tall content scrolls inside
the popup. Vendor/Knowledge detail views show content rather than repeating the
serial, validation status, reviewer or validation date already in their libraries.

For isolated Vite verification, start `app.main:app` on another loopback port
with isolated `DATABASE_URL` and `DATABASE_URL_2`, `SCHEDULER_ENABLED=false` and no
source credentials. Migrate the preview module database before starting it.
Set `ITOM_MODULE_API_PROXY` to that backend URL when starting Vite on 5173.
Only vendor, knowledge and asset routes use this optional proxy; the existing operations
routes continue to read from 8080. Browser navigation never leaves 5173.
Build previews into a separate directory with `npm run build -- --outDir <path>`
so verification does not replace production-served frontend assets.
For the isolated browser journeys, install `requirements-browser.txt` and an
available Edge/Chromium browser, set `ITOM_BROWSER_FRONTEND_DIR` to that build,
then run:

```powershell
.venv\Scripts\python.exe -m pytest tests\browser\test_vendor_management.py tests\browser\test_knowledge_centre.py tests\browser\test_asset_reviews.py --run-browser -q
```

## Linux service

The template `systemd/itom.service` starts `.venv/bin/python -m uvicorn app.main:app` on loopback port 8080. Adapt its user, group, working directory and executable path to the installation. Create the virtual environment, install dependencies, configure `.env`, and run both `alembic upgrade head` and `alembic -c alembic-modules.ini upgrade head` before enabling the service. The template does not perform migrations.

Use a separately configured authenticated TLS reverse proxy for shared-network access. The app currently does not provide its own authentication; restrict inventory and manual sync access at the deployment boundary.

## Containers

`Dockerfile` runs FastAPI on port 8000 as a non-root user. Compose adds PostgreSQL and NGINX, bound to `127.0.0.1:8080` by default. Set `POSTGRES_PASSWORD` in the Compose environment or local `.env` before starting; there is no fallback password. If it contains URL-reserved characters, encode it for the API connection URL or configure `DATABASE_URL` separately.

```bash
docker compose build api
docker compose up -d postgres
docker compose run --rm api python -m alembic upgrade head
docker compose run --rm api python -m alembic -c alembic-modules.ini upgrade head
docker compose up --build -d
docker compose ps
docker compose logs api
```

Compose forwards database configuration, the read-only asset workbook mount and `PORT` to the API. Configure explicit runtime environment/secrets for source credentials, proxy settings, `ENVIRONMENT=production` and a strong `SECRET_KEY`; `.env` is excluded from the image. Raw `data/` files are not mounted into the web root, and NGINX rejects `/data` requests.
Compose fixes `DATABASE_URL_2` to `/app/data/modules/modules.db` inside the
`modules_data` persistent volume, writable by the API's non-root user. Do not
delete that volume during upgrades. Back it up independently of `postgres_data`.
The existing Compose health check remains primary liveness; also verify
`/ready/modules` before routing users to the module UI.

Keep the loopback binding unless an authenticated gateway protects inventory, exports, and manual sync. The application has no sign-in or sync rate limit. Sync API responses hide stored messages, stack traces, and diagnostic context; administrators can investigate the run ID using restricted backend records/logs.

Apply Alembic migrations against the intended database before starting the production API. Production startup does not create tables. The supplied container health check uses `/healthz`; independently verify `/ready` before allowing traffic. The [audit](CODEBASE_AUDIT_2026-10-08.md) records remaining deployment and migration limitations.

### SolarWinds source groups

Revision `0008_solarwinds_groups` adds the source group/membership tables and
nullable audit counts. Stop the local supervisor, back up the configured database,
apply `alembic upgrade head`, and restart the supervisor. The next normal
SolarWinds sync populates the hierarchy; before that, the UI reports that no group
snapshot is available. Confirm `/ready`, the latest successful SolarWinds run's
group counts, and `/api/v1/solarwinds/groups`. Reconcile IDs and descendant device
sets with SWIS rather than historical fleet counts. A failed hierarchy extraction
keeps the last complete node/group snapshot and its original freshness timestamp.
Opening or refreshing the group browser only reads the CMDB.

Revision `0009_group_site_scores` preserves stable source group IDs and adds
explicit reviewed links to canonical/Intune locations. For this rollout, stop
the local supervisor, create a checked SQLite backup, upgrade to head, ingest
NodeCategory and NodeType through the normal locked SolarWinds sync, then restart.
Verify unique fleet/category counts, group coverage, selected summaries and
snapshot evidence. Combined starts unavailable without explicit approved links;
use the local administration command documented in
[dashboard Site Scores](DASHBOARD_SITE_SCORES.md). PostgreSQL DDL compilation
does not replace a migration test against an isolated PostgreSQL server.

## Operational checks

- `/healthz`: process liveness.
- `/ready`: database connectivity and migration head.
- `/api/v1/system/freshness`: last successful source refreshes.
- `/api/v1/sync/status`: last source attempts and failures.
- `python scripts/run_live_sync.py --source all`: explicitly fetch and persist live telemetry; requires credentials and source connectivity.

Keep databases, snapshot files, backups and exports out of the image and Git. Back up the configured datastore before schema changes. See [troubleshooting](TROUBLESHOOTING.md).
# Local endpoint reconciliation preview

On loopback port 8081, Digital Workspace includes a browser-only pilot for
CrowdStrike and Zscaler. Load a complete, sanitized JSON test snapshot for
each source using the format shown in the panel. Reloading clears the
snapshots; a failed replacement retains the previous file. CSV exports are
derived from the filtered test rows, not from either vendor's live fleet.
Do not upload credentials or production inventory. This preview does not
enable ingestion, write the CMDB, or assign five-platform compliance.

### Device fields for the two-source pilot

The staging preview opens in automated CMDB mode. While open it polls the
same-origin `/api/v1/system/freshness` endpoint every minute after the previous
read finishes. For a changed successful fresh sync it pages `/api/v1/cmdb/cis`
by source and checks the success timestamp again after retrieval. Incomplete,
stale, or failed sources are excluded from current coverage. Last good records
remain in storage. Local test files are supported in a separate mode and are
never mixed into automated counts. The browser does not trigger ingestion.
No current vendor inventory is implied by a successful freshness request.
For Ivanti cloud verify the Neurons People and Device Inventory API and the
tenant's app registration before onboarding. Do not enable live collection in
the default isolated staging launcher. Keep the two-source pilot available for
testing its activity rules.

For an independently deployable preview, build from `frontend-revamp` with
`npm run build -- --mode endpoint-preview`. Publish only the generated
`frontend/endpoint-pilot/` directory beneath the verified 8081 static root;
leave the existing portal shell unchanged. Open
`http://127.0.0.1:8081/endpoint-pilot/endpoint-preview.html` on the staging machine.
The link opens the Digital Workspace reconciliation component in an isolated
preview frame. It makes no authenticated portal API requests; the integrated
view in the current React shell also exposes the component as a workspace tab.
Coverage and missing counts require both complete test snapshots. Activity uses
the latest snapshot timestamp as its reference, not the browser clock. A device
is active if any valid last seen falls within the inclusive 30-day window;
inactivity requires both sources loaded and old timestamps for every reported
identity. Otherwise activity is unknown. A filtered CSV reflects the same
coverage delta and activity columns as the inventory.

These are documented vendor fields, not findings about the tenant. A read-only
test run must confirm the product, scopes, pagination, timestamp representation,
and which optional fields are populated before enabling live reconciliation.

| UI evidence | Falcon Hosts | Zscaler Client Connector |
|---|---|---|
| Match and source identity | `hostname`, `device_id` | `machineHostname`, `udid` |
| OS and installed client version | `os_version`, `agent_version` | `osVersion`, `agentVersion` |
| Device last seen (not ITOM sync time) | `last_seen` | `last_seen_time`, if returned; do not silently substitute registration time |
| User context | `last_login_user` (not the assigned owner) | `user` (not necessarily the owner) |
| Source-specific details | `serial_number`, `status` (host status) | `registrationState`, `tunnelVersion` |

Use the [CrowdStrike host model](https://github.com/CrowdStrike/gofalcon/blob/main/falcon/models/deviceapi_device_swagger.go)
and [Falcon Hosts operations](https://github.com/CrowdStrike/falconpy/blob/main/src/falconpy/_endpoint/_hosts.py)
for the Falcon adapter. For Zscaler, verify the tenant has the **Client Connector**
inventory service described by its [device model](https://github.com/zscaler/zscaler-sdk-python/blob/master/zscaler/zcc/models/devices.py)
and [device operations](https://github.com/zscaler/zscaler-sdk-python/blob/master/zscaler/zcc/devices.py);
a ZIA API URL does not establish access to that service.

Select a hostname to see each source's evidence separately. Missing fields are
not reported, not false. Shared hostnames with multiple IDs need identity review.
Presence, registration and last contact do not establish online state, encryption,
agent health, patch compliance, or vulnerability findings.
