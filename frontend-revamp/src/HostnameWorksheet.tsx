import { useEffect, useId, useRef, useState } from "react";
import type { ReactNode } from "react";
import { getJson, HttpReadError } from "./api";
import { GovernanceInventory, GovIcon, useCoverage } from "./GovernanceInventory";
import type { Coverage } from "./GovernanceInventory";
import { coveragePercent, coveragePlatforms, hostnameColumns, masterColumns, masterCsvRows,
  masterDetailValues, snapshotDate } from "./governance";
import type { CoverageItem, CoveragePlatform, InventoryKind } from "./governance";
import { downloadCsv } from "./data";
import { ModuleKeyDialog } from "./ModuleAccess";
import "./governance.css";

const sources = coveragePlatforms;
const sourceHints: Record<CoveragePlatform, string> = {
  crowdstrike: "Endpoint security", ivanti: "Endpoint management",
  intune: "Device management", zscaler: "Network access client",
};

const labels = {
  all: "Master data", crowdstrike: "CrowdStrike reporting", missing_crowdstrike: "CrowdStrike gaps",
  ivanti: "Ivanti reporting", missing_ivanti: "Ivanti gaps",
  intune: "Intune reporting", missing_intune: "Intune gaps",
  zscaler: "Zscaler reporting", missing_zscaler: "Zscaler gaps",
} as const;
const recordCount = (value: number) => value.toLocaleString();
type Filter = keyof typeof labels;
type GapFilter = Extract<Filter, `missing_${string}`>;
const deviceTypes = [["workstation", "Workstation"], ["laptop", "Laptop"],
  ["desktop", "Desktop"], ["server", "Server"]] as const;
const platforms = [["crowdstrike_only", "CrowdStrike only"], ["ivanti_only", "Ivanti only"],
  ["intune_only", "Intune only"], ["zscaler_only", "Zscaler only"],
  ["both", "CrowdStrike and Ivanti"], ["all_sources", "All 4 sources"]] as const;
const lastSeenOptions = [["", "Any time"], ["1", "Within 1 day"], ["5", "Within 5 days"],
  ["15", "Within 15 days"], ["30", "Within 30 days"], ["over_30", "Older than 30 days"],
  ["unknown", "Not reported"]] as const;
type MasterFilters = {
  deviceTypes: (typeof deviceTypes)[number][0][];
  platforms: (typeof platforms)[number][0][];
  lastSeen: (typeof lastSeenOptions)[number][0];
};
const emptyFilters: MasterFilters = { deviceTypes: [], platforms: [], lastSeen: "" };

function toggle<T>(values: T[], value: T, checked: boolean) {
  return checked ? [...values, value] : values.filter(existing => existing !== value);
}

function GapInventory({ filter, revision }: { filter: GapFilter; revision: number }) {
  const [page, setPage] = useState(1);
  const [showKey, setShowKey] = useState(false);
  const { current, retry } = useCoverage(
    `/governance/platform-coverage?filter=${filter}&include_items=true&page=${page}&page_size=25`, revision,
  );
  const data = current?.data;
  return <div className="cg-panel__body">
    {!current && <p className="cg-state" role="status">Loading records…</p>}
    {current?.error && <p className="cg-state cg-state--error" role="alert">{current.error}
      <button className="button button--secondary" type="button" onClick={retry}>Retry</button>
      {current.needsKey && <button className="button button--secondary" type="button"
        onClick={() => setShowKey(true)}>Enter access key</button>}
    </p>}
    {current?.needsKey && showKey && <ModuleKeyDialog onClose={() => setShowKey(false)}
      onUnlock={() => { setShowKey(false); retry(); }}/>}
    {data && <>
      <p className="cg-state" role="status">{recordCount(data.total)} matching hostnames{data.items.length > 0 &&
        ` · Showing ${recordCount((data.page - 1) * data.page_size + 1)}–${recordCount((data.page - 1) * data.page_size + data.items.length)}`}</p>
      {data.items.length ? <ul className="cg-host-grid" aria-label="Matching hostnames">{data.items.map((row, i) => {
        const missing = filter.slice("missing_".length);
        const observed = sources.filter(([key]) => row[key]).map(([key, name]) => ({ key, name, observed: true }));
        const presence = [...observed, ...sources.filter(([key]) => key === missing)
          .map(([key, name]) => ({ key, name, observed: false }))];
        return <li key={`${page}-${i}`} className="cg-host-card">
          <span className="cg-icon-box"><GovIcon name="monitor"/></span>
          <span className="cg-host-card__copy">
            <strong>{row.name === "[withheld]" ? "Name withheld" : row.name}</strong>
            <small>{observed.length === 1 ? `Observed only in ${observed[0].name}`
              : observed.length ? `Observed in ${observed.length} other tools` : "Not observed"}</small>
          </span>
          <ul className="cg-tags" aria-label="Source presence">{presence.map(source =>
            <li key={source.key} className={`cg-tag ${source.observed ? "cg-tag--observed" : "cg-tag--missing"}`}>
              {source.name} · {source.observed ? "Observed" : "Not observed"}</li>)}</ul>
        </li>;
      })}</ul> : <p>No matching hostnames on this page.</p>}
      {data.items.some(row => row.name === "[withheld]") && <p>Each withheld row represents one distinct hostname.</p>}
      {(data.page > 1 || data.total > data.page_size) && <nav aria-label="Gap inventory pages">
        <button className="button button--secondary" type="button" disabled={data.page <= 1}
          onClick={() => setPage(data.page - 1)}>Previous</button>
        <button className="button button--secondary" type="button" disabled={data.page * data.page_size >= data.total}
          onClick={() => setPage(data.page + 1)}>Next</button>
      </nav>}
    </>}
  </div>;
}

export function HostnameWorksheet({ revision }: { revision: number }) {
  const [detail, setDetail] = useState<{ filter: Exclude<Filter, GapFilter>; count: number }>();
  const [gapFilter, setGapFilter] = useState<GapFilter>("missing_crowdstrike");
  const [inventory, setInventory] = useState<{ source: CoveragePlatform; kind: InventoryKind; count: number }>();
  const [page, setPage] = useState(1);
  const [filters, setFilters] = useState(emptyFilters);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState("");
  const [exportNeedsKey, setExportNeedsKey] = useState(false);
  // Several controls open the same drill-down, so focus returns to the exact control used.
  const lastButton = useRef<string | null>(null);
  const buttons = useRef<Record<string, HTMLButtonElement | null>>({});
  const heading = useRef<HTMLHeadingElement>(null);
  const gapHeading = useRef<HTMLHeadingElement>(null);
  const lastSeenId = useId();
  const reconciliationId = useId();
  const detailId = useId();
  const gapId = useId();
  const gapHeadingId = useId();
  const master = detail?.filter === "all";
  const filtering = master && (filters.deviceTypes.length > 0 || filters.platforms.length > 0 || filters.lastSeen !== "");
  const selection = new URLSearchParams({ filter: detail?.filter ?? "all" });
  if (filtering) {
    for (const type of filters.deviceTypes) selection.append("device_type", type);
    for (const platform of filters.platforms) selection.append("platform", platform);
    if (filters.lastSeen) selection.set("last_seen", filters.lastSeen);
  }
  const path = `/governance/platform-coverage?${selection}&include_items=${!!detail}&page=${page}&page_size=25`;
  const { current, retry } = useCoverage(path, revision);
  const data = current?.data;
  useEffect(() => {
    if (detail) heading.current?.focus();
  }, [detail]);
  useEffect(() => {
    if (!detail && !inventory && data && lastButton.current) {
      buttons.current[lastButton.current]?.focus();
      lastButton.current = null;
    }
  }, [data, detail, inventory]);
  function updateFilters(next: MasterFilters) {
    setPage(1);
    setExportError("");
    setExportNeedsKey(false);
    setFilters(next);
  }
  function linked(id: string, filter: Exclude<Filter, GapFilter>, count: number, text = recordCount(count),
    label = `${labels[filter]}: ${recordCount(count)} hostnames`) {
    return <button type="button" className="coverage-number" aria-label={label}
      ref={el => { buttons.current[id] = el; }}
      onClick={() => {
        lastButton.current = id;
        if (filter === "all") { updateFilters(emptyFilters); setDetail({ filter, count }); }
        else setInventory({ source: filter, kind: "reporting", count });
      }}>{text}</button>;
  }
  function coverage(id: string, key: (typeof sources)[number][0], name: string, names: number, count: number) {
    const value = coveragePercent(count, names);
    return value ? linked(id, key, count, value,
      `${name} coverage: ${value}. View ${recordCount(count)} reporting hostnames`)
      : <span className="cg-unavailable">Not available</span>;
  }
  function exportSummary(summary: Coverage["summary"]) {
    downloadCsv("cyber-governance-summary.csv", ["Platform", "Master data", "Reporting", "Gaps"],
      sources.map(([key, name]) => [name, String(summary.names), String(summary[key]),
        String(summary.names - summary[key])]));
  }
  // The summary layout stays visible while loading or after a failed read; values never fall back to zero.
  const summary = detail ? undefined : data?.summary;
  const show = (render: (s: Coverage["summary"]) => ReactNode) => summary ? render(summary)
    : <span className="cg-placeholder">{current?.error ? "Unavailable" : "Loading…"}</span>;
  const detailCopy = "Combined CrowdStrike, Ivanti, Intune and Zscaler hostnames. Filter by device type, platform, or last seen.";
  const readState = <>
    {!current && <p className="cg-state" role="status">{detail ? "Loading records…" : "Loading coverage…"}</p>}
    {current?.error && <p className="cg-state cg-state--error" role="alert">{current.error}{" "}
      <button className="button button--secondary" type="button" onClick={retry}>Retry</button></p>}
    {current?.needsKey && <ModuleKeyDialog onUnlock={retry}
      onClose={() => { setPage(1); setDetail(undefined); }}/>}
  </>;
  async function exportInventory() {
    setExporting(true);
    setExportError("");
    setExportNeedsKey(false);
    try {
      const result = await getJson<{ total: number; items: CoverageItem[] }>(
        `/governance/platform-coverage-export?${selection}`,
      );
      if (result.items.length !== result.total) throw new Error("Inventory export was incomplete; retry.");
      downloadCsv("master-data.csv", masterColumns, masterCsvRows(result.items));
    } catch (error) {
      setExportError(error instanceof Error ? error.message : "Inventory export failed.");
      setExportNeedsKey(error instanceof HttpReadError && error.status === 401);
    } finally {
      setExporting(false);
    }
  }
  if (inventory) return <GovernanceInventory {...inventory} revision={revision}
    onBack={() => setInventory(undefined)}/>;
  return <section className={`coverage-sheet cg${master ? " coverage-sheet-master" : ""}`}>
    {!detail ? <>
      <header className="cg-hero">
        <div className="cg-hero__copy">
          <p className="cg-kicker">Cyber asset reconciliation</p>
          <h1>Cyber Governance</h1>
          <p>Reconcile last-known endpoint coverage across CrowdStrike, Ivanti, Intune and Zscaler against the master inventory.</p>
        </div>
        <div className="cg-hero__actions">
          <span className="cg-badge"><span className="cg-badge__dot" aria-hidden="true"/>Last-known inventory</span>
          <button className="button button--secondary cg-action" type="button" disabled={!data}
            onClick={() => data && exportSummary(data.summary)}><GovIcon name="external"/>Export summary</button>
        </div>
      </header>
      {readState}
      <>
        <div className="cg-kpis">
          <article className="cg-kpi cg-kpi--master">
            <span className="cg-icon-box"><GovIcon name="database"/></span>
            <div>
              <h2>Master data</h2>
              <p className="cg-kpi__value">{show(s => linked("card-all", "all", s.names))}</p>
              <p className="cg-kpi__hint">Distinct hostnames in the governed inventory</p>
            </div>
          </article>
          {sources.map(([key, name]) => <article key={key} className={`cg-kpi cg-kpi--source cg-kpi--${key}`}>
            <h2>{name}</h2>
            <p className="cg-kpi__hint">{sourceHints[key]}</p>
            <dl className="cg-kpi__metrics">
              <div><dt>Reporting</dt><dd>{show(s => linked(`card-${key}`, key, s[key]))}</dd></div>
              <div><dt>Coverage</dt><dd>{show(s => coverage(`card-${key}-coverage`, key, name, s.names, s[key]))}</dd></div>
            </dl>
          </article>)}
        </div>
        <section className="cg-panel" aria-labelledby={reconciliationId}>
          <header className="cg-panel__header">
            <div>
              <p className="cg-eyebrow">Source reconciliation</p>
              <h2 id={reconciliationId}>Coverage and inventory gaps</h2>
              <p>Select any linked value to review its hostnames.</p>
            </div>
            <span className="cg-pill">Last-known inventory</span>
          </header>
          <div className="cg-table-scroll" tabIndex={0} role="region" aria-label="Scrollable platform coverage">
            <table className="cg-recon-table" aria-label="Platform coverage">
              <thead><tr><th scope="col">Platform</th><th scope="col">Reporting</th><th scope="col">Gaps</th>
                <th scope="col">Coverage</th></tr></thead>
              <tbody>{sources.map(([key, name]) => <tr key={key}
                className={summary?.names && gapFilter === `missing_${key}` ? "cg-row--selected" : undefined}>
                <th scope="row"><span className="cg-platform">
                  <span className={`cg-icon-box cg-icon-box--${key}`}><GovIcon name="monitor"/></span>
                  <span><strong>{name}</strong><small>{sourceHints[key]} inventory</small></span>
                </span></th>
                <td>{show(s => linked(`table-${key}`, key, s[key]))}</td>
                <td>{show(s => s.names > 0 ? <button type="button" className="coverage-number coverage-number--gap"
                  aria-label={`${labels[`missing_${key}`]}: ${recordCount(s.names - s[key])} hostnames`}
                  ref={el => { buttons.current[`table-missing_${key}`] = el; }}
                  onClick={() => {
                    lastButton.current = `table-missing_${key}`;
                    setGapFilter(`missing_${key}`);
                    setInventory({ source: key, kind: "gaps", count: s.names - s[key] });
                  }}>{recordCount(s.names - s[key])}</button> : "0")}</td>
                <td>{show(s => coverage(`table-${key}-coverage`, key, name, s.names, s[key]))}</td>
              </tr>)}</tbody>
            </table>
          </div>
          <p className="cg-panel__note"><GovIcon name="alert"/>
            <span>{summary && !summary.names && "No active named inventory. "}A gap means a hostname was reported by at
              least one other tool but not this one; it does not confirm a missing agent.</span></p>
        </section>
        {!!summary?.names && <section className="cg-panel" id={gapId} aria-labelledby={gapHeadingId}>
          <header className="cg-panel__header">
            <div>
              <p className="cg-eyebrow">Linked inventory</p>
              <h2 id={gapHeadingId} tabIndex={-1} ref={gapHeading}>{labels[gapFilter]}</h2>
              <p>Representative hostnames for the selected count.</p>
            </div>
            <button type="button" className="button button--secondary cg-action"
              ref={el => { buttons.current["linked-open"] = el; }}
              onClick={() => {
                const key = gapFilter.slice("missing_".length) as CoveragePlatform;
                lastButton.current = "linked-open";
                setInventory({ source: key, kind: "gaps", count: summary.names - summary[key] });
              }}><GovIcon name="external"/>Open endpoint inventory</button>
          </header>
          <GapInventory key={gapFilter} filter={gapFilter} revision={revision}/>
        </section>}
      </>
    </> : <>
      <div className="cg-detail-bar">
        <button className="button button--secondary" type="button" disabled={master && exporting}
          onClick={() => { setPage(1); setDetail(undefined); }}><GovIcon name="back"/>Back to summary</button>
        <h1>Cyber Governance</h1>
      </div>
      <section className="cg-panel" aria-labelledby={detailId}>
        <header className="cg-panel__header">
          <div>
            <p className="cg-eyebrow">Linked inventory</p>
            <h2 id={detailId} tabIndex={-1} ref={heading}>{labels[detail.filter]}</h2>
            <p>{detailCopy}</p>
          </div>
          {data && master && <button className="button button--secondary cg-action" type="button"
            disabled={exporting} onClick={() => void exportInventory()}><GovIcon name="external"/>
            {exporting ? "Exporting…" : master ? "Export master data CSV" : "Export inventory CSV"}
          </button>}
        </header>
        <div className="cg-panel__body">
          {master && <div className="coverage-filters">
            <fieldset disabled={exporting}>
              <legend>Device type</legend>
              <div className="coverage-filter-options">
                {deviceTypes.map(([value, label]) => <label key={value}>
                  <input type="checkbox" checked={filters.deviceTypes.includes(value)}
                    onChange={event => updateFilters({ ...filters,
                      deviceTypes: toggle(filters.deviceTypes, value, event.target.checked) })} />
                  {label}
                </label>)}
                <label><input type="checkbox" disabled />Thin Client</label>
                <label><input type="checkbox" disabled />VM</label>
              </div>
              <p>Workstation includes devices without a reported subtype. Laptop and Desktop use CrowdStrike chassis data. Thin Client and VM are not verified.</p>
            </fieldset>
            <fieldset disabled={exporting}>
              <legend>Platform</legend>
              <div className="coverage-filter-options">
                {platforms.map(([value, label]) => <label key={value}>
                  <input type="checkbox" checked={filters.platforms.includes(value)}
                    onChange={event => updateFilters({ ...filters,
                      platforms: toggle(filters.platforms, value, event.target.checked) })} />
                  {label}
                </label>)}
              </div>
            </fieldset>
            <div className="coverage-filter-actions">
              <label htmlFor={lastSeenId}>Last seen</label>
              <select id={lastSeenId} value={filters.lastSeen} disabled={exporting}
                onChange={event => {
                  const option = lastSeenOptions.find(([value]) => value === event.target.value);
                  if (option) updateFilters({ ...filters, lastSeen: option[0] });
                }}>
                {lastSeenOptions.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
              <button type="button" className="text-button" disabled={!filtering || exporting}
                onClick={() => updateFilters(emptyFilters)}>Clear filters</button>
            </div>
          </div>}
          {master && <p>Fields combine active CrowdStrike, Ivanti, Intune and Zscaler observations by hostname, not verified device identity.
            Device type, OS, serial and email prefer CrowdStrike and Ivanti; Intune and Zscaler fill OS, serial and user where those tools do not report.
            Different reported values show as Multiple values; missing fields show as Not reported.
            Last seen is the latest valid CrowdStrike, Ivanti or Intune device observation used by the filter.
            Agent status is not supplied by these feeds; platform presence does not prove a running agent.</p>}
          {readState}
          {data && <>
            <p className="cg-state" role="status">{recordCount(data.total)} matching hostnames{data.items.length > 0 &&
              ` · Showing ${recordCount((page - 1) * data.page_size + 1)}–${recordCount((page - 1) * data.page_size + data.items.length)}`}</p>
            {!filtering && data.total !== detail.count && <p>Inventory changed since you opened the summary. This table uses the latest count.</p>}
            {exportError && <p className="cg-state cg-state--error" role="alert">{exportError}</p>}
            {exportNeedsKey && <ModuleKeyDialog
              onUnlock={() => { setExportNeedsKey(false); void exportInventory(); }}
              onClose={() => setExportNeedsKey(false)}/>}
            {!data.items.length ? <p>No matching hostnames on this page.</p>
              : <div className="coverage-table-scroll" tabIndex={0} role="region"
                aria-label="Scrollable hostname inventory"><table aria-label="Matching hostnames"><thead><tr>
                {(master ? masterColumns : hostnameColumns).map(label => <th key={label} scope="col">{label}</th>)}
              </tr></thead><tbody>{data.items.map((row, i) => <tr key={`${page}-${i}`}>
                <th scope="row">{row.name === "[withheld]" ? "Name withheld" : row.name}</th>
                {sources.map(([key]) => <td key={key}>{row[key] ? "Yes" : "No"}</td>)}
                {master && masterDetailValues(row).map((value, index) => <td key={masterColumns[index + hostnameColumns.length]}>
                  {index === 4 ? snapshotDate(value) : index === 7 && row.name === "[withheld]"
                    ? "Withheld" : value || "Not reported"}
                </td>)}
</tr>)}</tbody></table></div>}
            {data.items.some(row => row.name === "[withheld]") && <p>Each withheld row represents one distinct hostname.</p>}
            {(page > 1 || data.total > data.page_size) && <nav aria-label="Record pages">
              <button className="button button--secondary" type="button" disabled={page === 1} onClick={() => setPage(n => n - 1)}>Previous</button>
              <button className="button button--secondary" type="button" disabled={page * data.page_size >= data.total} onClick={() => setPage(n => n + 1)}>Next</button>
            </nav>}
          </>}
        </div>
      </section>
    </>}
  </section>;
}
