import { useEffect, useMemo, useRef, useState } from "react";
import { downloadCsv } from "./data";
import { evidenceStatus, phaseKpis, phaseMatrix, readPhaseFile, sourceOf, sources, type Snapshots, type Source, type EvidenceStatus } from "./phaseOne";
import { pilotFields } from "./endpointPilot";
import { loadAutomatedPhaseSources } from "./livePhase";

export function PhaseOnePanel({ automatedOnly = false }: { automatedOnly?: boolean } = {}) {
  const [imports, setFiles] = useState<Snapshots>({});
  const [automatic, setAutomatic] = useState<Snapshots>({});
  const [automaticCurrent, setAutomaticCurrent] = useState<Snapshots>({});
  const [uncertain, setUncertain] = useState<Source[]>([]);
  const [manual, setManual] = useState(false);
  const files = manual ? imports : automatic;
  const cache = useRef<Snapshots>({});
  const [live, setLive] = useState<Record<string, string>>({});
  const [status, setStatus] = useState("Reading connector status…");
  const [revision, refresh] = useState(0);
  const [error, setError] = useState("");
  const [query, search] = useState("");
  const [filter, setFilter] = useState("");
  const [page, setPage] = useState(0);
  const [selected, select] = useState("");
  const [busy, setBusy] = useState(false);
  const [refreshBusy, setRefreshBusy] = useState(false);
  const [announcement, setAnnouncement] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function json(path: string) {
      const res = await fetch(path, {signal: AbortSignal.any([controller.signal, AbortSignal.timeout(20000)]), cache:"no-store"});
      if (!res.ok) throw new Error("Staging API read failed");
      return res.json();
    }
    async function read() {
      setRefreshBusy(true);
      setAnnouncement("Refreshing connector freshness and persisted inventories.");
      try {
        const path = "/api/v1/system/freshness";
        const body = await json(path);
        if (!body?.sources || typeof body.sources !== "object" || Array.isArray(body.sources)) throw new Error();
        const result = await loadAutomatedPhaseSources(body, cache.current, json);
        if (!controller.signal.aborted) {
          cache.current = result.verified;
          setAutomatic(result.verified);
          setAutomaticCurrent(result.current);
          setUncertain(result.uncertain);
          setLive(result.live);
          setStatus("Connector status retrieved");
          setAnnouncement(`Refresh complete. ${result.verified && Object.keys(result.verified).length} persisted source inventories are available.`);
        }
      } catch {
        if (!controller.signal.aborted) {
          setStatus("Connector status unavailable");
          setAnnouncement("Refresh failed. Previously loaded persisted evidence remains visible.");
        }
      } finally {
        if (!controller.signal.aborted) {
          setRefreshBusy(false);
          timer = setTimeout(read, 60000);
        }
      }
    }
    void read();
    return () => {controller.abort(); clearTimeout(timer);};
  }, [revision]);
  const rows = useMemo(() => phaseMatrix(files, manual ? new Set<Source>() : new Set(uncertain)), [files, manual, uncertain]);
  const scoredSnapshots = manual ? files : automaticCurrent;
  const scoredRows = useMemo(() => phaseMatrix(scoredSnapshots), [scoredSnapshots]);
  const kpis = useMemo(() => phaseKpis(rows, files, scoredRows, scoredSnapshots), [rows, files, scoredRows, scoredSnapshots]);
  const completeCurrentCoverage = !manual && sources.every(source => Boolean(automaticCurrent[source]));
  const cards = [
    [completeCurrentCoverage ? "Observed hostnames" : "Last-known / persisted hostnames", kpis.observed, completeCurrentCoverage ? "Distinct names across current source coverage" : "Distinct names across available persisted snapshots"],
    ["Present in all four", kpis.covered, "Intune, Ivanti, CrowdStrike and Zscaler"],
    ["Source-only devices", kpis.only, "Reported by exactly one of four sources"],
    ["Four-source coverage", kpis.percent === null ? null : `${kpis.percent.toFixed(1)}%`, "Present in all four ÷ observed hostnames"],
  ] as const;
  const filtered = rows.filter(r => r.hostname.includes(query.trim().toUpperCase()) && (!filter || r.states[sources.findIndex(s=>s===filter)] === "No"));
  const clearMatrixFilters = () => { search(""); setFilter(""); setPage(0); select(""); };
  function StatusBadge({status, detail}: {status: EvidenceStatus; detail?: string}) {
    const icon = status === "Fresh" ? "✓" : status === "Stale" ? "!" : status === "Unavailable" ? "×" : "?";
    return <span className={`evidence-badge evidence-badge--${status.toLowerCase()}`} title={detail}>
      <span aria-hidden="true">{icon}</span>{status}
    </span>;
  }
  async function load(file: File) {
    setBusy(true); setError("");
    try {
      if (file.size > 8 * 1024 * 1024) throw new Error("Maximum snapshot size: 8 MiB.");
      const input: unknown = JSON.parse(await file.text());
      const source = sourceOf(input), snapshot = readPhaseFile(input);
      setFiles(old => ({...old, [source]:snapshot})); setPage(0); select("");
    } catch (e) {setError(e instanceof SyntaxError ? "Invalid JSON. Previous snapshot retained." : e instanceof Error ? e.message : "Could not read the file.");}
    finally {setBusy(false);}
  }
  const columns = ["Hostname", ...sources, "Observed sources", "Coverage delta"];
  return <section className="pilot-workspace" aria-label="Four-source reconciliation">
    <header className="workspace-hero"><div><p className="eyebrow">Digital Workspace / Phase 1</p><h1>Endpoint tool reconciliation</h1>
      <p className="hero__subtitle">Cross-source endpoint presence backed by persisted CMDB snapshots.</p></div></header>
    <aside className="freshness-warning" role="note">
      <strong>Freshness warning</strong>
      <span>{completeCurrentCoverage
        ? "All four sources have current successful coverage. Persisted evidence remains subject to source synchronization delay."
        : "Current four-source coverage is incomplete. Hostnames and counts below are last-known persisted evidence, not a confirmed live inventory."}</span>
    </aside>
    <section className="kpi-grid workspace-kpis" aria-label="Endpoint coverage KPIs">{cards.map(([label,value,note]) =>
      <article className="kpi-card" key={label}><div className="kpi-card__content"><p>{label}</p>
        <div className="kpi-card__value-row"><strong>{value ?? "—"}</strong></div><small>{note}</small></div></article>)}</section>
    <section className="panel pilot-section dex-status-panel" aria-busy={refreshBusy}><p className="eyebrow">Data availability</p><h2>Connector status</h2>
      <div className="dex-status-toolbar"><p role="status" aria-live="polite">{announcement || status}</p>
      <button className="button button--secondary" disabled={refreshBusy} onClick={()=>{setStatus("Refreshing connector status…");refresh(n=>n+1);}}>
        {refreshBusy ? "Refreshing…" : "Refresh status"}
      </button></div>
      <div className="pilot-evidence-grid">{sources.map(s=>{
        const badge = evidenceStatus(live[s], Boolean(files[s]), uncertain.includes(s));
        return <article key={s}><div className="source-card__heading"><h3>{s}</h3><StatusBadge status={badge} /></div>
          <p>{live[s] ?? (status === "Connector status retrieved" ? "Unknown · not reported by freshness API" : "Unavailable · previous status could not be refreshed")}</p>
        </article>;
      })}</div></section>
    <section className="panel pilot-section"><h2>{manual ? "Compare complete test snapshots" : "Automated endpoint inventory"}</h2>
      {!automatedOnly && <label>Data mode <select value={manual ? "test" : "auto"} onChange={e=>{setManual(e.target.value==="test");select("");setPage(0);setFilter("");search("");}}>
        <option value="auto">Automated CMDB</option><option value="test">Local test files</option></select></label>}
      {!manual && <p>Persisted snapshots remain visible with freshness labels. Only fresh, successfully synced sources are scored as current coverage.</p>}
      {manual && <><p>Local files only. Counts below are from imported snapshots, not live vendor inventory. Refreshing the page clears these files.</p>
      <label>Load a sanitized snapshot <input type="file" accept=".json" disabled={busy} onChange={e=>{const f=e.target.files?.[0];e.target.value="";if(f)void load(f);}}/></label>
      <details><summary>JSON format</summary><code>{'{"source":"Ivanti","asOf":"2026-01-01T00:00:00Z","devices":[{"hostname":"TEST-PC","id":"test-1"}]}'}</code>
      <p>Supply one complete snapshot per source. Allowed names: {sources.join(", ")}.</p></details>
      {error && <p role="alert">{error}</p>}</>}
      <div className="pilot-evidence-grid">{sources.map(s=><article key={s}><h3>{s}</h3>{files[s] ? `${files[s].hosts.size} unique hostnames · ${files[s].duplicates} duplicate rows · ${files[s].asOf}` : "Snapshot unavailable"}</article>)}</div>
      <p>Coverage measures source presence. Agent-policy compliance is not scored.</p></section>
    <section className="panel inventory-panel pilot-section"><h2>Device matrix</h2><div className="table-tools pilot-tools">
      <label>Search hostname <input type="search" value={query} onChange={e=>{search(e.target.value);setPage(0);}}/></label>
      <label>Coverage filter <select value={filter} onChange={e=>{setFilter(e.target.value);setPage(0);}}><option value="">All devices</option>{sources.map(s=><option key={s} value={s}>Missing {s}</option>)}</select></label>
      <button disabled={!filtered.length} onClick={()=>downloadCsv("phase-one-coverage.csv",columns,filtered.map(r=>[r.hostname,...r.states,String(r.count),r.delta]))}>Export filtered CSV</button></div>
      <div className="table-wrap"><table><thead><tr>{columns.map(c=><th key={c}>{c}</th>)}</tr></thead><tbody>
      {filtered.slice(page*50,page*50+50).map(r=><tr key={r.hostname}><td><button className="inventory-link" onClick={()=>select(r.hostname)}>{r.hostname}</button></td>{r.states.map((v,i)=>{
        const sourceStatus = !files[sources[i]] ? "Unavailable" : manual ? "Unknown" : uncertain.includes(sources[i]) && v !== "Unknown" ? "Stale" : v === "Unknown" ? "Unknown" : "Fresh";
        const label = v.startsWith("Yes") ? "Present" : v === "No" ? "Not present" : sourceStatus === "Unavailable" ? "Unavailable" : "Unknown";
        return <td key={sources[i]}><StatusBadge status={sourceStatus as EvidenceStatus} detail={v}/><span className="matrix-state">{label}</span></td>;
      })}<td>{r.count}</td><td>{r.delta}</td></tr>)}</tbody></table>
      {!filtered.length && <div className="empty-state empty-state--actionable" role="status">
        <strong>{rows.length ? "No hostnames match the current search or filter." : "No persisted endpoint evidence is currently available."}</strong>
        <span>{rows.length ? "Clear the filters to return to the complete persisted matrix." : "Refresh connector status or switch to the endpoint inventory tab to inspect managed records."}</span>
        {rows.length > 0 && <button className="button button--secondary" onClick={clearMatrixFilters} type="button">Clear search and filters</button>}
      </div>}
      </div>
      <div className="table-footer">{filtered.length} results <button disabled={!page} onClick={()=>setPage(page-1)}>Previous</button><button disabled={50*(page+1)>=filtered.length} onClick={()=>setPage(page+1)}>Next</button></div>
      {selected && <><h3>Evidence: {selected}</h3><div className="pilot-evidence-grid">{sources.map(s=><article key={s}><h4>{s}</h4>
        {!files[s] ? "Unavailable" : !files[s].hosts.has(selected) ? "Not in snapshot" : [...files[s].hosts.get(selected)!.values()].map(row=><dl key={row.id}><dt>Source ID</dt><dd>{row.id}</dd>{Object.entries(pilotFields[s]).map(([k,label])=><div key={k}><dt>{label}</dt><dd>{row[k] ?? "Not reported"}</dd></div>)}</dl>)}</article>)}</div></>}
    </section></section>;
}
