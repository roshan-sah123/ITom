import { useMemo, useState } from "react";
import { downloadCsv } from "./data";
import { parsePilotSnapshot, pilotFields, pilotSources, reconcilePilot, summarizePilot } from "./endpointPilot";
import type { PilotSnapshot, PilotSource } from "./endpointPilot";

export function EndpointPilot() {
  const [sources, setSources] = useState<Record<PilotSource, PilotSnapshot | null>>({ CrowdStrike: null, Zscaler: null });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [query, setQuery] = useState("");
  const [gap, setGap] = useState(false);
  const [provider, setProvider] = useState("");
  const [activity, setActivity] = useState("");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  const rows = useMemo(() => reconcilePilot(sources.CrowdStrike, sources.Zscaler), [sources]);
  const comparable = Boolean(sources.CrowdStrike && sources.Zscaler);
  const hasData = Boolean(sources.CrowdStrike || sources.Zscaler);
  const metrics = useMemo(() => summarizePilot(rows, comparable), [rows, comparable]);
  function matchesStatus(hostname: string) {
    if (!status.trim()) return true;
    return pilotSources.some(s => (!provider || provider === s) &&
      [...(sources[s]?.hosts.get(hostname)?.values() ?? [])].some(item =>
        (item.host_status ?? item.registration_state ?? "").toUpperCase().includes(status.trim().toUpperCase())));
  }
  const filtered = rows.filter(r => r.hostname.includes(query.trim().toUpperCase()) && (!gap || r.count === 1) &&
    (!provider || (provider === "CrowdStrike" ? r.crowdstrike : r.zscaler) === "Yes") &&
    (!activity || r.activity === activity) && matchesStatus(r.hostname));
  const kpis = [
    ["Unique hostnames", hasData ? rows.length : null, "Union of available snapshots"],
    ["Present in both", metrics.both, "CrowdStrike and Zscaler"],
    ["Coverage gaps", comparable ? rows.length - (metrics.both ?? 0) : null, "Present in only one source"],
    ["Two-source coverage", metrics.pct === null ? null : `${metrics.pct.toFixed(1)}%`, "Present in both ÷ unique hostnames"],
  ] as const;
  async function load(source: PilotSource, file: File) {
    setBusy(true);
    setError("");
    try {
      if (file.size > 8 * 1024 * 1024) throw new Error("File exceeds 8 MiB.");
      const snapshot = parsePilotSnapshot(JSON.parse(await file.text()), source);
      setSources(prev => ({ ...prev, [source]: snapshot }));
      setPage(0);
      setSelected(null);
    } catch (e) {
      setError(`${source}: ${e instanceof SyntaxError ? "Invalid JSON." : e instanceof Error ? e.message : "Could not read the file."} No snapshot was replaced.`);
    } finally { setBusy(false); }
  }
  return <section className="pilot-workspace" aria-label="Endpoint reconciliation pilot">
    <header className="workspace-hero"><div><p className="eyebrow">Digital Workspace / Endpoint assurance</p><h1>Endpoint reconciliation</h1>
      <p className="hero__subtitle">Compare endpoint coverage and investigate gaps between CrowdStrike and Zscaler.</p></div>
      <span className="freshness">Staging · Test snapshots only</span></header>
    <section className="kpi-grid workspace-kpis" aria-label="Reconciliation KPIs">{kpis.map(([label,value,note]) =>
      <article className="kpi-card" key={label}><div className="kpi-card__content"><p>{label}</p>
        <div className="kpi-card__value-row"><strong>{value ?? "—"}</strong></div><small>{note}</small></div></article>)}</section>
    <section className="panel pilot-section"><p className="eyebrow">Source availability</p><h2>Inventory snapshots</h2>
    <div className="pilot-evidence-grid">{pilotSources.map(source => <article key={source}>
      <h3>{source === "CrowdStrike" ? "CrowdStrike Falcon Hosts" : "Zscaler Client Connector"}</h3>
      <p>{source === "CrowdStrike" ? "Sensor inventory and last contact with Falcon." : "Enrolled devices, registration and client version."}</p>
      <strong>{sources[source] ? `${sources[source].hosts.size} unique hostnames` : "No test snapshot"}</strong>
      <p>Snapshot time: {sources[source]?.asOf ?? "Unavailable"}</p>
      <p>Missing from this source: {(source === "CrowdStrike" ? metrics.missingCs : metrics.missingZs) ?? "Unavailable"}</p>
      <p>Duplicate rows: {sources[source]?.duplicates ?? "Unavailable"} · Last API sync: Never</p>
    </article>)}</div>
    <details><summary>Load test snapshots</summary><p>Use complete, sanitized JSON fixtures only. Files are read in this view, not uploaded.</p><code>{'{"source":"CrowdStrike","asOf":"2026-01-01T00:00:00Z","devices":[{"id":"test-1","hostname":"TEST-PC","agent_version":"test-version"}]}'}</code>
      {pilotSources.map(source => <p key={source}>{source} optional fields: <code>{Object.keys(pilotFields[source]).join(", ")}</code></p>)}
      <p>For Zscaler, set source to Zscaler. Absence is calculated against the entire file.</p>
    {pilotSources.map(source => <p key={source}><label>{source} snapshot{" "}
      <input type="file" accept=".json,application/json" disabled={busy} onChange={e => {
        const file = e.target.files?.[0]; e.target.value = ""; if (file) void load(source, file);
      }} /></label>{" "}{sources[source] ? `${sources[source].hosts.size} unique hostnames; ${sources[source].duplicates} repeated records; snapshot ${sources[source].asOf}` : "Unavailable"}</p>)}
    </details>{error && <p role="alert">{error}</p>}</section>
    <section className="panel pilot-section"><p className="eyebrow">Decision metrics</p><h2>Device activity</h2>
      <p>Active: <strong>{hasData ? metrics.active : "—"}</strong> · Inactive: <strong>{hasData ? metrics.inactive : "—"}</strong> · Unknown: <strong>{hasData ? metrics.unknown : "—"}</strong></p>
      <p>Uses reported last seen in the 30 days ending at the latest loaded snapshot. Missing evidence is not inactivity.</p>
      <details><summary>Compliance and security metrics</summary><p>Five-platform compliance, unmanaged devices, unhealthy agents, BitLocker, patch compliance and vulnerabilities are not assessed. These require additional sources, an authoritative inventory or approved policy rules.</p></details>
    </section>
    <section className="panel inventory-panel pilot-section"><p className="eyebrow">Detailed view</p><h2>Reconciled device inventory</h2>
    <p role="status">{sources.CrowdStrike || sources.Zscaler ? `${rows.length} observed hostnames.` : "No inventory loaded."} {comparable ? `${rows.filter(r => r.count === 2).length} present in both test snapshots.` : "Two-source coverage unavailable."} Presence does not establish policy compliance.</p>
    <div className="table-tools pilot-tools"><label>Search hostname <input type="search" value={query} onChange={e => { setQuery(e.target.value); setPage(0); }} /></label>
      <label>Data provider <select value={provider} onChange={e => {setProvider(e.target.value); setPage(0);}}><option value="">All providers</option>{pilotSources.map(s=><option key={s}>{s}</option>)}</select></label>
      <label>Activity <select value={activity} onChange={e=>{setActivity(e.target.value); setPage(0);}}><option value="">All activity</option>{["Active","Inactive","Unknown"].map(a=><option key={a}>{a}</option>)}</select></label>
      <label>Reported status <input placeholder="Host or registration status" value={status} onChange={e=>{setStatus(e.target.value); setPage(0);}} /></label>
      <label><input type="checkbox" disabled={!comparable} checked={gap} onChange={e => { setGap(e.target.checked); setPage(0); }} /> Source-only devices</label>
      <button className="button button--secondary" disabled={!filtered.length} onClick={() => downloadCsv("endpoint-pilot.csv", ["Hostname", "CrowdStrike", "Zscaler", "Observed sources", "Coverage delta", "Activity"],
        filtered.map(r => [r.hostname, r.crowdstrike, r.zscaler, String(r.count), r.delta, r.activity]))}>Export filtered CSV</button></div>
    <div className="table-wrap"><table><thead><tr>{["Hostname", "CrowdStrike", "Zscaler", "Observed sources", "Coverage delta", "Activity"].map(h => <th key={h}>{h}</th>)}</tr></thead>
      <tbody>{filtered.slice(page * 50, (page + 1) * 50).map(r => <tr key={r.hostname}><td><button className="inventory-link" aria-expanded={selected === r.hostname} onClick={() => setSelected(selected === r.hostname ? null : r.hostname)}>{r.hostname}</button></td><td>{r.crowdstrike}</td><td>{r.zscaler}</td><td>{r.count}</td><td>{r.delta}</td><td>{r.activity}</td></tr>)}</tbody></table></div>
    <div className="table-footer">{filtered.length} results
      <button disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</button>
      <button disabled={(page + 1) * 50 >= filtered.length} onClick={() => setPage(page + 1)}>Next</button></div>
    {selected && <section aria-label={`Source evidence for ${selected}`}>
      <h3>Source evidence: {selected}</h3>
      <div className="pilot-evidence-grid">{pilotSources.map(source => {
        const snapshot = sources[source];
        const matches = snapshot?.hosts.get(selected);
        return <article key={source}><h4>{source}</h4>
          {!snapshot ? <p>Source unavailable</p> : !matches ? <p>Not present in this snapshot</p> : <>
            {matches.size > 1 && <p>Multiple source IDs share this hostname. Review before treating them as one physical device.</p>}
            {[...matches.values()].map(item => <dl key={item.id}>
              <dt>Source device ID</dt><dd>{item.id}</dd>
              {Object.entries(pilotFields[source]).map(([key, label]) => <div key={key}><dt>{label}</dt><dd>{item[key] ?? "Not reported"}</dd></div>)}
            </dl>)}</>}
        </article>;
      })}</div>
      <p>Encryption, patch compliance, vulnerabilities and current online status are not assessed by this comparison.</p>
    </section>}
  </section></section>;
}
