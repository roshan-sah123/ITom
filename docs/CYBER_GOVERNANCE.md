# Cyber Governance: source inventory worksheet

Open [Cyber Governance on the staging machine](http://127.0.0.1:8081/cyber-governance). **Master data** is the union of active, nonblank CrowdStrike, Ivanti, Microsoft Intune and Zscaler hostnames, trimmed and uppercased without removing domain suffixes. **Reporting** counts distinct names in the selected tool. **Gaps** are master names absent from that tool, not proof of a missing agent. Click any count for its paginated hostname list. Neither stale inventory nor a matching name proves current device identity or compliance.

Open a platform's gap count and choose **Export gaps CSV** to download every
matching hostname, not just the current page. The file contains the hostname
and four presence columns only, with the same access and hostname disclosure
rules as the gap view.

Open the **Master data** count to filter by **Device type**, **Platform**,
and **Last seen**. Selections within Device type or Platform match any
selected option; different filter groups must all match. Changing or clearing
a filter returns to page one. The summary counts are not filtered.

- **Device type:** Workstation includes devices without a verified subtype.
  Laptop and Desktop require an explicit CrowdStrike chassis value on a
  Workstation. Conflicting known roles or subtypes are not resolved by guessing.
  Thin Client and VM are unavailable until there is verified source evidence.
  Previously stored records gain subtype evidence only when ingestion updates them.
- **Platform:** CrowdStrike only, Ivanti only, Intune only and Zscaler only
  mean no other of the four tools reports the hostname. CrowdStrike and Ivanti
  requires both of those tools; All 4 sources requires every tool. All are based
  on active hostname presence, not a claim that agents are running.
- **Last seen:** Within 1, 5, 15, or 30 days includes the cutoff. Older than
  30 days excludes it. The newest valid, nonfuture device timestamp from
  CrowdStrike `last_seen`, Ivanti `last_checkin_datetime` or Intune
  `lastSyncDateTime` applies; Zscaler registration time is not a device
  observation. **Not reported** matches hostnames without one;
  ingestion timestamps are never used as a substitute.

Choose **Export master data CSV** to download all hostnames matching the
selected filters from one snapshot, not just the current page.
The table and CSV contain Hostname, In CrowdStrike, In Ivanti, In Intune,
In Zscaler, Device type, Workstation subtype, OS version, Platform,
Device last seen (UTC), Last signed-in user, User email, Serial number, and
Agent status. The CSV
keeps full UTC timestamp precision; the table displays dates to the minute.
The same hostname disclosure policy applies to both.

Device role, subtype, and last seen use exactly the evidence used by the
filters. Device type and User email come only from CrowdStrike and Ivanti. OS
version and serial use the sole distinct, nonblank CrowdStrike/Ivanti value;
only when neither reports one do Intune and Zscaler values fill the field.
Conflicting values show **Multiple values**. Last signed-in user prefers
CrowdStrike `last_login_user`, then Ivanti `LoginName`, then Intune
`userPrincipalName`, then Zscaler registered user
(conflicting values within the chosen source show **Multiple values**). It is
never derived from owner email. A missing value in one tool does not override
known evidence in the other. OS version strings are compared exactly rather than
assuming different vendor labels describe the same OS. Emails and full serials
require full-inventory disclosure; masked mode preserves existing restrictions.
Agent status is **Not reported** because neither connector persists verified
agent-health evidence. It is not inferred from recency, inventory presence,
or Ivanti's derived availability.

Select **View source inventory and sync status** to check freshness or inspect individual records, including Intune. Source record totals are not distinct-hostname counts. The summary export contains counts only.

Zscaler (ZIA device list) appears in source inventory with its own sync history.
Its records show hostname, device ID (UDID), OS, registered user, agent version,
registration state (Active if any registration is active), vendor, model and
last registration time, subject to the same disclosure rules. Devices with
several user registrations are one record; the active, latest registration
supplies the user. Registration is not evidence of last sign-in, device
availability or agent health. Zscaler does not change the CrowdStrike?Ivanti
hostname comparison.

Open the Ivanti or CrowdStrike active-record count for the native source
fields. Ivanti shows discovery ID, device and display names, OS, source type
and system type, both owner email fields, login name, last seen, patch percentage and
compliance status. CrowdStrike shows device ID, hostname, serial, OS, agent
version, last seen, product type, email and last login user. Missing,
invalid or withheld values show as not reported; the source inventory view
preserves separate records even when hostnames match. These additional native
fields are not included in the hostname reporting CSV.

Select an Ivanti or CrowdStrike **Reporting** count to view and export the
source-specific hostname inventory, including OS version, device type and
user email where reported. The export retrieves the selection from one
database snapshot; it contains sensitive inventory and follows the same
disclosure policy as the view.

Ivanti email comes from `Owner.Email` or `LDAPUser.PrimaryOwner.Email` when
the reported values agree. CrowdStrike email comes from `email`, not the
last-login username. Device type uses the source's explicit Server or
Workstation type (`System.Type` or `Type` for Ivanti, `product_type_desc` for
CrowdStrike). Other or conflicting values remain unreported. OS version is
the source-reported `OS.Version` or `os_version`. Fields absent from the
source cannot be populated; new fields appear only after a subsequent
successful or partial staging ingestion updates the records.

The Ivanti adapter explicitly selects these source properties and validates the
selection and scroll ID in each same-tenant continuation. The tenant may not
provide `LastSeenDate`, `PatchCompliancePercentage`, or `ComplianceStatus`;
do not infer them from unrelated evidence. The two Ivanti email fields are
retained separately when full inventory is enabled, while a conflicting pair
is not collapsed into a single email. CrowdStrike last login is not an email.
Full inventory must be enabled to retain emails and disclose the extended
source fields.

The connectors currently scan the full source inventory, not a source-side
incremental feed. Persistence looks up existing source IDs in bounded batches;
it still updates observations transactionally and applies retirement only
after a validated complete scan. Ivanti normalizes each page before requesting
the next, retaining normalized observations rather than the full raw inventory.
Its logs report aggregate scan progress after pages return; they do not prove
progress while an individual request is stalled.

## Architecture and data flow

1. Scheduled adapters read Microsoft Graph managed devices (Intune), Ivanti tenant inventory, CrowdStrike Falcon hosts, and the Zscaler Internet Access device list. They identify observations by the vendor's native ID.
2. `SyncService` validates and persists observations to the primary telemetry database. `configuration_items` identifies rows by `(source_system, source_id)`; `sync_runs` records ingestion attempts. The separate modules database is not an inventory source. No data migration is required.
3. The governance repository reads active rows from the four allowed sources. The service formats source evidence and applies the configured disclosure policy. A browser visit or CSV download does **not** poll a vendor or start a sync.
4. The React worksheet shows source counts, latest attempts and last successful syncs. Record pages show stored evidence, not live device state. Missing evidence remains unavailable. Counts can change between requests while ingestion is running.

**Reading the timestamps:** a successful ingestion time is not the time a user or device last appeared. Partial runs may update validated observations but cannot retire absent rows or advance successful freshness. A failed scan leaves last-known data available. Last signed-in user and assigned user are different facts; a hostname alone proves neither.

## HTTP contract

| Request | Response |
|---|---|
| `GET /api/v1/governance/platform-coverage?filter=all&page=1&page_size=25` | Distinct hostname counts (`summary`), filtered `total`, and ordered `items`. Filters: `all`, `crowdstrike`, `ivanti`, `intune`, `zscaler`, and `missing_` plus any of those four. `summary` has `names`, `crowdstrike`, `ivanti`, `intune`, `zscaler`; each item has the same four presence booleans. Use `include_items=false` for aggregates only. |
| `GET /api/v1/governance/platform-coverage-export?filter=all` | All matching hostnames from one database snapshot. Accepts the same filters and disclosure policy as the worksheet, including `missing_crowdstrike`, `missing_ivanti`, `missing_intune`, and `missing_zscaler` for gap exports. |
| `GET /api/v1/governance/sources` | `sources[]` with `source`, `active_records`, `last_success_at`, `last_attempt_status`. |
| `GET /api/v1/governance/records?source=INTUNE&page=1&page_size=25` | `items[]`, `total`, `page`, `page_size`. Each item corresponds to one active native record from the requested source. For Ivanti and CrowdStrike, optional `source_fields` contains validated source-specific details when full inventory is enabled. |

Both coverage endpoints accept the following only with `filter=all`:
repeatable `device_type` (`workstation`, `laptop`, `desktop`, `server`),
repeatable `platform` (`crowdstrike_only`, `ivanti_only`, `intune_only`, `zscaler_only`, `both`, `all_sources`), and
one `last_seen` (`1`, `5`, `15`, `30`, `over_30`, `unknown`).

Supported `source` values are `INTUNE`, `IVANTI`, `CROWDSTRIKE`, and `ZSCALER`. Invalid query parameters are rejected. A database failure is not a successful empty result. Summary CSV contains aggregates, not device identifiers. `/dex-reconciliation` is a bookmark redirect only.

## Run and validate

Use the isolated staging environment described in [deployment](DEPLOYMENT.md). Supply approved vendor credentials only through private runtime configuration; never put tokens, database URLs, or inventory dumps in Git. To enable the Zscaler collector, set `ZSCALER_ENABLED=true` and configure `ZSCALER_PORTAL_TOKEN_URL`, `ZSCALER_PORTAL_BASE_URL`, `ZSCALER_PORTAL_CLIENT_ID`, and `ZSCALER_PORTAL_CLIENT_SECRET`. These settings replace the retired `ZCC_*` settings. Keep TLS verification enabled. Starting a job does not guarantee a completed scan.

```powershell
npm.cmd --prefix frontend-revamp run build
python -m pytest tests/test_governance_api.py tests/test_zscaler_ingestion.py -q
python -m pytest tests/browser/test_figma_revamp.py --run-browser -q -k governance_gap_csv
```

Production uses its own database and existing production runtime configuration.
Promote the backend and frontend together during a quiet sync window. Reconcile
each downloaded gap list with its hostname count after a successful Zscaler
sync. Use `/ready`, `/ready/modules`, and `/api/v1/sync/scheduler` to distinguish
runtime health from data freshness. Keep the existing hostname disclosure and
record access checks; never copy the staging environment or database into production.
