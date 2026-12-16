import { useEffect, useId, useRef, useState } from "react";
import { getJson, HttpReadError } from "./api";
import { coverageColumns, coverageCsvRows, coveragePlatforms, hostnameColumns, masterColumns, masterCsvRows,
  masterDetailValues, snapshotDate } from "./governance";
import type { CoverageItem, CoveragePlatform } from "./governance";
import { downloadCsv } from "./data";
import { ModuleKeyDialog } from "./ModuleAccess";
import "./governance.css";

const labels = {
  all: "Master data", crowdstrike: "CrowdStrike reporting", missing_crowdstrike: "CrowdStrike gaps",
  ivanti: "Ivanti reporting", missing_ivanti: "Ivanti gaps",
  intune: "Intune reporting", missing_intune: "Intune gaps",
  zscaler: "Zscaler reporting", missing_zscaler: "Zscaler gaps",
} as const;
const recordCount = (value: number) => value.toLocaleString();
type Filter = keyof typeof labels;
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

type Coverage = {
  summary: { names: number } & Record<CoveragePlatform, number>;
  total: number; page: number; page_size: number;
  items: CoverageItem[];
};

function message(error: unknown) {
  if (error instanceof HttpReadError) {
    if (error.status === 401) return "Sign in to view coverage.";
    if (error.status === 403) return "You do not have permission to view coverage.";
    if (error.status === 503) return "Coverage is temporarily unavailable.";
  }
  return "Could not load coverage. Check your connection and retry.";
}

export function HostnameWorksheet({ revision }: { revision: number }) {
  const [detail, setDetail] = useState<{ filter: Filter; count: number }>();
  const [page, setPage] = useState(1);
  const [filters, setFilters] = useState(emptyFilters);
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<{ key: string; data?: Coverage; error?: string; needsKey?: boolean }>();
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState("");
  const [exportNeedsKey, setExportNeedsKey] = useState(false);
  const lastButton = useRef<Filter | null>(null);
  const buttons = useRef<Partial<Record<Filter, HTMLButtonElement | null>>>({});
  const heading = useRef<HTMLHeadingElement>(null);
  const lastSeenId = useId();
  const master = detail?.filter === "all";
  const filtering = master && (filters.deviceTypes.length > 0 || filters.platforms.length > 0 || filters.lastSeen !== "");
  const selection = new URLSearchParams({ filter: detail?.filter ?? "all" });
  if (filtering) {
    for (const type of filters.deviceTypes) selection.append("device_type", type);
    for (const platform of filters.platforms) selection.append("platform", platform);
    if (filters.lastSeen) selection.set("last_seen", filters.lastSeen);
  }
  const path = `/governance/platform-coverage?${selection}&include_items=${!!detail}&page=${page}&page_size=25`;
  const key = `${path}:${revision}:${attempt}`;
  useEffect(() => {
    const controller = new AbortController();
    void getJson<Coverage>(path, controller.signal).then(data => {
      if (!controller.signal.aborted) setResult({ key, data });
    }, error => {
      if (!controller.signal.aborted) setResult({
        key, error: message(error), needsKey: error instanceof HttpReadError && error.status === 401,
      });
    });
    return () => controller.abort();
  }, [path, key]);
  const current = result?.key === key ? result : undefined;
  const data = current?.data;
  const reporting = coveragePlatforms.some(([key]) => key === detail?.filter);
  useEffect(() => {
    if (detail) heading.current?.focus();
  }, [detail]);
  useEffect(() => {
    if (!detail && data && lastButton.current) {
      buttons.current[lastButton.current]?.focus();
      lastButton.current = null;
    }
  }, [data, detail]);
  function updateFilters(next: MasterFilters) {
    setPage(1);
    setExportError("");
    setExportNeedsKey(false);
    setFilters(next);
  }
  function number(filter: Filter, count: number) {
    return <button type="button" className="coverage-number" aria-label={`${labels[filter]}: ${recordCount(count)} hostnames`}
      ref={el => { buttons.current[filter] = el; }}
      onClick={() => { lastButton.current = filter; updateFilters(emptyFilters); setDetail({ filter, count }); }}>
      {recordCount(count)}</button>;
  }
  async function exportInventory(filter: Filter) {
    setExporting(true);
    setExportError("");
    setExportNeedsKey(false);
    try {
      const result = await getJson<{ total: number; items: CoverageItem[] }>(
        `/governance/platform-coverage-export?${selection}`,
      );
      if (result.items.length !== result.total) throw new Error("Inventory export was incomplete; retry.");
      if (filter === "all") {
        downloadCsv("master-data.csv", masterColumns, masterCsvRows(result.items));
      } else if (filter.startsWith("missing_")) {
        downloadCsv(`${filter.slice("missing_".length)}-gaps.csv`, hostnameColumns, coverageCsvRows(result.items, false));
      } else {
        downloadCsv(`${filter}-inventory.csv`, coverageColumns, coverageCsvRows(result.items));
      }
    } catch (error) {
      setExportError(error instanceof Error ? error.message : "Inventory export failed.");
      setExportNeedsKey(error instanceof HttpReadError && error.status === 401);
    } finally {
      setExporting(false);
    }
  }
  return <section className={`coverage-sheet${master ? " coverage-sheet-master" : ""}`}>
    <h1>Cyber Governance</h1>
    {!detail ? <p>CrowdStrike, Ivanti, Intune and Zscaler · Last-known hostname inventory</p> : <>
      <button className="text-button" disabled={exporting}
        onClick={() => { setPage(1); setDetail(undefined); }}>Back to summary</button>
      <h2 tabIndex={-1} ref={heading}>{labels[detail.filter]}</h2>
    </>}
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
    {!current && <p role="status">{detail ? "Loading records…" : "Loading coverage…"}</p>}
    {current?.error && <p role="alert">{current.error} <button className="text-button" onClick={() => setAttempt(n => n + 1)}>Retry</button></p>}
    {current?.needsKey && <ModuleKeyDialog onUnlock={() => setAttempt(n => n + 1)}
      onClose={() => { setPage(1); setDetail(undefined); }}/>}
    {data && (!detail ? <>
      <div className="coverage-master"><strong>Master data</strong>{number("all", data.summary.names)}</div>
      <table aria-label="Platform coverage"><thead><tr><th scope="col">Platform</th><th scope="col">Reporting</th><th scope="col">Gaps</th></tr></thead>
        <tbody>{coveragePlatforms.map(([s, label]) =>
          <tr key={s}><th scope="row">{label}</th>
            <td>{number(s, data.summary[s])}</td><td>{number(`missing_${s}`, data.summary.names - data.summary[s])}</td></tr>)}</tbody>
      </table>
      <p>{!data.summary.names && "No active named inventory. "}Select a count to see its hostnames. A gap means observed only in the other tools, not a confirmed missing agent.</p>
      <button className="button" type="button" onClick={() => downloadCsv("cyber-governance-summary.csv",
        ["Platform", "Master data", "Reporting", "Gaps"],
        coveragePlatforms.map(([s, label]) => [
          label, String(data.summary.names),
          String(data.summary[s]), String(data.summary.names - data.summary[s]),
        ]))}>Export summary CSV</button>
    </> : <>
      <p role="status">{recordCount(data.total)} matching hostnames{data.items.length > 0 &&
        ` · Showing ${recordCount((page - 1) * data.page_size + 1)}–${recordCount((page - 1) * data.page_size + data.items.length)}`}</p>
      {!filtering && data.total !== detail.count && <p>Inventory changed since you opened the summary. This table uses the latest count.</p>}
      <button className="button" type="button" disabled={exporting}
        onClick={() => void exportInventory(detail.filter)}>
        {exporting ? "Exporting…" : master ? "Export master data CSV" : reporting ? "Export inventory CSV" : "Export gaps CSV"}
      </button>
      {exportError && <p role="alert">{exportError}</p>}
      {exportNeedsKey && detail && <ModuleKeyDialog
        onUnlock={() => { setExportNeedsKey(false); void exportInventory(detail.filter); }}
        onClose={() => setExportNeedsKey(false)}/>}
      {data.items.length ? <div className="coverage-table-scroll" tabIndex={0} role="region"
        aria-label="Scrollable hostname inventory"><table aria-label="Matching hostnames"><thead><tr>
        {(master ? masterColumns : hostnameColumns).map(label => <th key={label} scope="col">{label}</th>)}
        {reporting && <><th scope="col">OS version</th><th scope="col">Device type</th><th scope="col">User email</th>
          <th scope="col">Serial number</th><th scope="col">Last signed-in user</th>
          <th scope="col">Device last seen (UTC)</th><th scope="col">BitLocker status</th></>}
      </tr></thead><tbody>{data.items.map((row, i) => <tr key={`${page}-${i}`}>
        <th scope="row">{row.name === "[withheld]" ? "Name withheld" : row.name}</th>
        {coveragePlatforms.map(([key]) => <td key={key}>{row[key] ? "Yes" : "No"}</td>)}
        {master && masterDetailValues(row).map((value, index) => <td key={masterColumns[index + hostnameColumns.length]}>
          {index === 4 ? snapshotDate(value) : index === 7 && row.name === "[withheld]"
            ? "Withheld" : value || "Not reported"}
        </td>)}
        {reporting && <><td>{row.os || "Not reported"}</td>
          <td>{row.device_type || "Not reported"}</td><td>{row.user_email || "Not reported"}</td>
          <td>{row.name === "[withheld]" ? "Withheld" : row.serial || "Not reported"}</td>
          <td>{row.last_signed_in_user || "Not reported"}</td><td>{snapshotDate(row.last_seen ?? null)}</td>
          <td title="These inventory feeds do not supply a verified BitLocker protection status.">Not reported</td></>}</tr>)}</tbody></table></div>
        : <p>No matching hostnames on this page.</p>}
      {data.items.some(row => row.name === "[withheld]") && <p>Each withheld row represents one distinct hostname.</p>}
      {(page > 1 || data.total > data.page_size) && <nav aria-label="Record pages">
        <button className="button" disabled={page === 1} onClick={() => setPage(n => n - 1)}>Previous</button>
        <button className="button" disabled={page * data.page_size >= data.total} onClick={() => setPage(n => n + 1)}>Next</button>
      </nav>}
    </>)}
  </section>;
}
