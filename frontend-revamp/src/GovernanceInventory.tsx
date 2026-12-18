import { useEffect, useId, useRef, useState } from "react";
import type { ReactNode } from "react";
import { getJson, HttpReadError } from "./api";
import { downloadCsv } from "./data";
import { ModuleKeyDialog } from "./ModuleAccess";
import { coverageColumns, coverageCsvRows, coveragePlatforms, hostnameColumns, inventoryPlatformLabels, inventoryQuery,
  lastSeenLabel, platformLabel, scopePlatforms, snapshotDate } from "./governance";
import type { CoverageItem, CoveragePlatform, InventoryDeviceType, InventoryKind, InventoryLastSeen,
  InventoryPlatform } from "./governance";

const iconPaths = {
  database: <><ellipse cx="12" cy="5" rx="8" ry="3" /><path d="M4 5v7c0 1.66 3.58 3 8 3s8-1.34 8-3V5" />
    <path d="M4 12v7c0 1.66 3.58 3 8 3s8-1.34 8-3v-7" /></>,
  monitor: <><rect x="3" y="4" width="18" height="13" rx="2" /><path d="M8 21h8m-4-4v4" /></>,
  external: <><path d="M14 4h6v6m0-6-9 9" /><path d="M19 13v6a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h6" /></>,
  alert: <><path d="M12 3 2.8 19h18.4Z" /><path d="M12 9v4m0 3h.01" /></>,
  back: <path d="M15 6l-6 6 6 6" />,
  chevron: <path d="m7 10 5 5 5-5" />,
} satisfies Record<string, ReactNode>;

export function GovIcon({ name }: { name: keyof typeof iconPaths }) {
  return <svg aria-hidden="true" className="cg-icon" viewBox="0 0 24 24" width="18" height="18" fill="none"
    stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">{iconPaths[name]}</svg>;
}

export type Coverage = {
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

export function useCoverage(path: string, revision: number) {
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<{ key: string; data?: Coverage; error?: string; needsKey?: boolean }>();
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
  return { current: result?.key === key ? result : undefined, retry: () => setAttempt(n => n + 1) };
}

const sourceNames = Object.fromEntries(coveragePlatforms) as Record<CoveragePlatform, string>;
const deviceTypes: readonly (readonly [InventoryDeviceType, string])[] = [
  ["workstation", "Workstation"], ["laptop", "Laptop"], ["desktop", "Desktop"], ["server", "Server"]];
const lastSeenOptions: readonly (readonly [InventoryLastSeen, string])[] = [["", "All activity"], ["1", "Last 1 day"],
  ["5", "Last 5 days"], ["15", "Last 15 days"], ["30", "Last 30 days"], ["over_30", "Older than 30 days"],
  ["unknown", "Not reported"]];
const recordCount = (value: number) => value.toLocaleString();

function MultiSelect<T extends string>({ label, options, value, onChange, disabled = false, unavailable = [] }: {
  label: string; options: readonly (readonly [T, string])[]; value: T[]; onChange: (next: T[]) => void;
  disabled?: boolean; unavailable?: string[];
}) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    const outside = (event: PointerEvent) => { if (!root.current?.contains(event.target as Node)) setOpen(false); };
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape") { setOpen(false); trigger.current?.focus(); }
    };
    const blur = (event: FocusEvent) => {
      if (event.relatedTarget && !root.current?.contains(event.relatedTarget as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    root.current?.addEventListener("focusout", blur);
    const node = root.current;
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
      node?.removeEventListener("focusout", blur);
    };
  }, [open]);
  const chosen = options.filter(([option]) => value.includes(option)).map(([, text]) => text);
  return <div className="cg-filter" ref={root}>
    <span className="cg-filter__label" id={`${id}-label`}>{label}</span>
    <button ref={trigger} type="button" className="cg-select" aria-expanded={open} aria-controls={`${id}-menu`}
      aria-labelledby={`${id}-label ${id}-value`} disabled={disabled} onClick={() => setOpen(state => !state)}>
      <span id={`${id}-value`}>{chosen.length ? chosen.join(", ") : options.length === 1 ? options[0][1] : "All"}</span>
      <GovIcon name="chevron"/>
    </button>
    {open && <fieldset id={`${id}-menu`} className="cg-menu">
      <legend className="sr-only">{label}</legend>
      <label><input type="checkbox" checked={!value.length} onChange={() => onChange([])}/>All</label>
      {options.map(([option, text]) => <label key={option}>
        <input type="checkbox" checked={value.includes(option)} onChange={event => onChange(event.target.checked
          ? [...value, option] : value.filter(existing => existing !== option))}/>{text}</label>)}
      {unavailable.map(text => <label key={text} className="cg-menu__unavailable">
        <input type="checkbox" disabled/>{text}<small>Not verified</small></label>)}
    </fieldset>}
  </div>;
}

function sourceChips(row: CoverageItem, reported: boolean) {
  const chips = coveragePlatforms.filter(([key]) => row[key] === reported);
  return chips.length ? <span className="cg-chips">{chips.map(([key, label]) =>
    <span key={key} className={`cg-chip cg-chip--${key}`}>{label}</span>)}</span> : "None";
}

function deviceType(row: CoverageItem) {
  if (row.workstation_subtype) return row.workstation_subtype;
  return row.device_type ?? "Not reported";
}

export function GovernanceInventory({ source, kind, count, revision, onBack }: {
  source: CoveragePlatform; kind: InventoryKind; count: number; revision: number; onBack: () => void;
}) {
  const [page, setPage] = useState(1);
  const [types, setTypes] = useState<InventoryDeviceType[]>([]);
  const [platforms, setPlatforms] = useState<InventoryPlatform[]>([]);
  const [lastSeen, setLastSeen] = useState<InventoryLastSeen>("");
  const [showKey, setShowKey] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState("");
  const [exportNeedsKey, setExportNeedsKey] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const lastSeenId = useId();
  const panelId = useId();
  const name = sourceNames[source];
  const scope = scopePlatforms(source, kind);
  const gaps = kind === "gaps";
  const filtering = types.length > 0 || platforms.length > 0 || lastSeen !== "";
  const query = inventoryQuery(source, kind, { deviceTypes: types, platforms, lastSeen });
  const { current, retry } = useCoverage(
    `/governance/platform-coverage?${query}&include_items=true&page=${page}&page_size=25`, revision,
  );
  const data = current?.data;
  useEffect(() => heading.current?.focus(), []);
  function change(update: () => void) {
    update();
    setPage(1);
    setExportError("");
    setExportNeedsKey(false);
  }
  async function exportInventory() {
    setExporting(true);
    setExportError("");
    setExportNeedsKey(false);
    try {
      const result = await getJson<{ total: number; items: CoverageItem[] }>(`/governance/platform-coverage-export?${query}`);
      if (result.items.length !== result.total) throw new Error("Inventory export was incomplete; retry.");
      // Gap exports keep the presence-only contract; reporting exports include source details.
      if (gaps) downloadCsv(`${source}-gaps.csv`, hostnameColumns, coverageCsvRows(result.items, false));
      else downloadCsv(`${source}-inventory.csv`, coverageColumns, coverageCsvRows(result.items));
    } catch (error) {
      setExportError(error instanceof HttpReadError && error.status === 401
        ? "Enter the shared module access key to export." : error instanceof Error ? error.message : "Inventory export failed.");
      setExportNeedsKey(error instanceof HttpReadError && error.status === 401);
    } finally {
      setExporting(false);
    }
  }
  const title = kind === "reporting" ? `${name} reporting devices` : `${name} gap devices`;
  return <section className="coverage-sheet cg cg-inventory" aria-labelledby={panelId}>
    <header className="cg-hero">
      <div className="cg-hero__copy">
        <div className="cg-hero__crumbs">
          <button type="button" className="cg-back" disabled={exporting} onClick={onBack}>
            <GovIcon name="back"/>Back to summary</button>
          <p className="cg-kicker">{name} {kind === "reporting" ? "reporting" : "gaps"}</p>
        </div>
        <h1>{kind === "reporting" ? "Reporting device inventory" : "Gap device inventory"}</h1>
        <p>{kind === "reporting"
          ? `Review endpoint identity, operating system and source coverage for hostnames observed in ${name}.`
          : `Review hostnames reported by other tools but not by ${name}. A gap does not confirm a missing agent.`}</p>
      </div>
      <div className="cg-hero__actions">
        <span className="cg-badge"><span className="cg-badge__dot" aria-hidden="true"/>Last-known inventory</span>
        <button className="button button--secondary cg-action" type="button" disabled={exporting || !data?.total}
          onClick={() => void exportInventory()}><GovIcon name="external"/>{exporting ? "Exporting…" : "Export inventory"}</button>
      </div>
    </header>
    {exportError && <p className="cg-state cg-state--error" role="alert">{exportError}</p>}
    {exportNeedsKey && <ModuleKeyDialog onClose={() => setExportNeedsKey(false)}
      onUnlock={() => { setExportNeedsKey(false); void exportInventory(); }}/>}
    <section className="cg-panel">
      <header className="cg-panel__header">
        <div>
          <p className="cg-eyebrow">Endpoint inventory</p>
          <h2 id={panelId} tabIndex={-1} ref={heading}>{title}</h2>
          <p>Use the filters to narrow last-known source records.</p>
        </div>
        <span className="cg-pill">{filtering ? "Filtered results" : "All results"}</span>
      </header>
      <div className="cg-toolbar">
        <MultiSelect label="Device type" options={deviceTypes} value={types} disabled={exporting}
          unavailable={["Thin client", "VM"]} onChange={next => change(() => setTypes(next))}/>
        <div className="cg-filter">
          <label className="cg-filter__label" htmlFor={lastSeenId}>Last seen</label>
          <select id={lastSeenId} className="cg-select" value={lastSeen} disabled={exporting} onChange={event => {
            const option = lastSeenOptions.find(([value]) => value === event.target.value);
            if (option) change(() => setLastSeen(option[0]));
          }}>{lastSeenOptions.map(([value, text]) => <option key={value} value={value}>{text}</option>)}</select>
        </div>
        <MultiSelect label="Platform" options={scope.map(platform => [platform, inventoryPlatformLabels[platform]] as const)}
          value={platforms} disabled={exporting || scope.length === 1} onChange={next => change(() => setPlatforms(next))}/>
        <button type="button" className="button button--secondary cg-clear" disabled={!filtering || exporting}
          onClick={() => change(() => { setTypes([]); setPlatforms([]); setLastSeen(""); })}>Clear filters</button>
      </div>
      <div className="cg-panel__body">
        <p className="cg-filter-note">Device type uses CrowdStrike and Ivanti roles; Workstation includes devices without a
          reported subtype, and Laptop and Desktop use CrowdStrike chassis data. {gaps
            ? "Last seen uses the latest CrowdStrike, Ivanti or Intune observation; gap lists show source presence only."
            : `Last seen uses ${name}'s own device observation${source === "zscaler" ? ", which Zscaler does not report" : ""}.`}
          {" "}Thin client, VM and agent health are not supplied by these feeds.</p>
        {!current && <p className="cg-state" role="status">Loading records…</p>}
        {current?.error && <p className="cg-state cg-state--error" role="alert">{current.error}
          <button className="button button--secondary" type="button" onClick={retry}>Retry</button>
          {current.needsKey && <button className="button button--secondary" type="button"
            onClick={() => setShowKey(true)}>Enter access key</button>}</p>}
        {current?.needsKey && showKey && <ModuleKeyDialog onClose={() => setShowKey(false)}
          onUnlock={() => { setShowKey(false); retry(); }}/>}
        {data && <>
          <p className="cg-state" role="status">{recordCount(data.total)} matching hostnames{data.items.length > 0 &&
            ` · Showing ${recordCount((data.page - 1) * data.page_size + 1)}–${recordCount((data.page - 1) * data.page_size + data.items.length)}`}</p>
          {!filtering && data.total !== count && <p>Inventory changed since you opened the summary. This table uses the latest count.</p>}
          {data.items.length ? <div className="cg-inventory-scroll" tabIndex={0} role="region" aria-label="Scrollable endpoint inventory">
            <table className="cg-inventory-table" aria-label={title}>
              <thead><tr>{(gaps ? ["Hostname", "Reported by", "Not reported by"]
                : ["Hostname", "Username", "Device type", "OS type", "Platform", "Last seen", "Agent status"])
                .map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
              <tbody>{data.items.map((row, index) => {
                const host = row.name === "[withheld]" ? "Name withheld" : row.name;
                const reported = sourceChips(row, true);
                if (gaps) return <tr key={`${data.page}-${index}`}>
                  <th scope="row">{host}</th><td>{reported}</td><td>{sourceChips(row, false)}</td>
                </tr>;
                return <tr key={`${data.page}-${index}`}>
                  <th scope="row">{host}</th>
                  <td>{row.last_signed_in_user || "Not reported"}</td>
                  <td>{deviceType(row)}</td>
                  <td>{row.os || "Not reported"}</td>
                  <td title={platformLabel(row)}>{reported}</td>
                  <td title={row.last_seen ? snapshotDate(row.last_seen) : undefined}>{lastSeenLabel(row.last_seen)}</td>
                  <td><span className="cg-chip cg-chip--neutral"
                    title="These inventory feeds do not supply verified agent health.">Not reported</span></td>
                </tr>;
              })}</tbody>
            </table>
          </div> : <p>No hostnames match these filters.</p>}
          {data.items.some(row => row.name === "[withheld]") && <p>Each withheld row represents one distinct hostname.</p>}
          {(data.page > 1 || data.total > data.page_size) && <nav aria-label="Endpoint inventory pages">
            <button className="button button--secondary" type="button" disabled={data.page <= 1}
              onClick={() => setPage(data.page - 1)}>Previous</button>
            <button className="button button--secondary" type="button" disabled={data.page * data.page_size >= data.total}
              onClick={() => setPage(data.page + 1)}>Next</button>
          </nav>}
        </>}
      </div>
    </section>
  </section>;
}
