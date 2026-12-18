import { useEffect, useRef, useState } from "react";
import { getJson, HttpReadError } from "./api";
import { downloadCsv } from "./data";
import { ModuleKeyDialog } from "./ModuleAccess";
import { HostnameWorksheet } from "./HostnameWorksheet";
import { recordsPath, snapshotDate, sourceNames, summaryColumns, summaryCsvRows } from "./governance";
import type { RecordPage, Source, SourceSummary } from "./governance";
import "./governance.css";

function readError(error: unknown) {
  if (error instanceof HttpReadError) {
    if (error.status === 401) return "Sign in to view governance data.";
    if (error.status === 403) return "You do not have permission to view governance data.";
    if (error.status === 503) return "Governance data is temporarily unavailable.";
  }
  return "Could not load governance data. Check your connection and retry.";
}

function useRead<T>(path: string, revision: number) {
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<{ key: string; data?: T; error?: string; needsKey?: boolean }>();
  const key = `${path}:${revision}:${attempt}`;
  useEffect(() => {
    const controller = new AbortController();
    void getJson<T>(path, controller.signal).then(data => {
      if (!controller.signal.aborted) setResult({ key, data });
    }, error => {
      if (!controller.signal.aborted) setResult({
        key, error: readError(error), needsKey: error instanceof HttpReadError && error.status === 401,
      });
    });
    return () => controller.abort();
  }, [path, key]);
  return { current: result?.key === key ? result : undefined, refresh: () => setAttempt(n => n + 1) };
}

function ReadAction({ error, refresh }: { error?: string; refresh: () => void }) {
  return <>{error && <p role="alert">{error}</p>}
    <button className="button button--secondary" type="button" onClick={refresh}>{error ? "Retry" : "Refresh"}</button></>;
}

function SourceTable({ revision, onOpen, restore }: {
  revision: number; onOpen: (row: SourceSummary) => void; restore?: Source;
}) {
  const { current, refresh } = useRead<{ sources: SourceSummary[] }>("/governance/sources", revision);
  const sources = current?.data?.sources;
  const returnTarget = useRef<HTMLButtonElement>(null);
  const pendingFocus = useRef(restore);
  const title = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (pendingFocus.current && current) {
      (returnTarget.current ?? title.current)?.focus();
      pendingFocus.current = undefined;
    }
  }, [current]);
  return <>
    <h1 tabIndex={-1} ref={title}>Cyber Governance</h1>
    <ReadAction error={current?.error} refresh={refresh}/>
    {!current && <p role="status">Loading sources…</p>}
    {sources && (sources.length ? <>
      <div className="governance-scroll"><table aria-label="Governance sources">
        <thead><tr>{summaryColumns.map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
        <tbody>{sources.map(row => <tr key={row.source}>
          <th scope="row">{sourceNames[row.source]}</th>
          <td><button className="governance-count" type="button" ref={row.source === restore ? returnTarget : undefined}
            aria-label={`${sourceNames[row.source]}: ${row.active_records.toLocaleString()} active records`}
            onClick={() => onOpen(row)}>{row.active_records.toLocaleString()}</button></td>
          <td>{snapshotDate(row.last_success_at)}</td><td>{row.last_attempt_status ?? "Not reported"}</td>
        </tr>)}</tbody>
      </table></div>
      <button className="button button--secondary" type="button" onClick={() => downloadCsv("cyber-governance-summary.csv", summaryColumns, summaryCsvRows(sources))}>Export summary CSV</button>
    </> : <p role="status">No governance sources reported.</p>)}
  </>;
}

function SourceRecords({ summary, revision, onBack }: { summary: SourceSummary; revision: number; onBack: () => void }) {
  const [page, setPage] = useState(1);
  const { current, refresh } = useRead<RecordPage>(recordsPath(summary.source, page), revision);
  const data = current?.data;
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), [page]);
  type Row = RecordPage["items"][number];
  const columns: { label: string; value: (row: Row) => string | number | null | undefined }[] =
    summary.source === "IVANTI" ? [
      { label: "Name", value: row => row.name },
      { label: "Discovery ID", value: row => row.source_id },
      { label: "Device name", value: row => row.source_fields?.device_name },
      { label: "Display name", value: row => row.source_fields?.display_name },
      { label: "OS version", value: row => row.os },
      { label: "Type", value: row => row.source_fields?.type },
      { label: "System type", value: row => row.source_fields?.system_type },
      { label: "Owner email", value: row => row.source_fields?.owner_email },
      { label: "LDAP primary owner email", value: row => row.source_fields?.primary_owner_email },
      { label: "Last seen (UTC)", value: row => snapshotDate(row.last_seen) },
      { label: "Patch compliance (%)", value: row => row.source_fields?.patch_compliance_pct },
      { label: "Compliance status", value: row => row.source_fields?.compliance_status },
    ] : summary.source === "CROWDSTRIKE" ? [
      { label: "Hostname", value: row => row.name },
      { label: "Device ID", value: row => row.source_id },
      { label: "Serial number", value: row => row.serial },
      { label: "OS version", value: row => row.os },
      { label: "Agent version", value: row => row.source_fields?.agent_version },
      { label: "Last seen (UTC)", value: row => snapshotDate(row.last_seen) },
      { label: "Product type", value: row => row.source_fields?.product_type_desc },
      { label: "Email", value: row => row.source_fields?.email },
      { label: "Last login user", value: row => row.user },
    ] : summary.source === "ZSCALER" ? [
      { label: "Hostname", value: row => row.name },
      { label: "Device ID", value: row => row.source_id },
      { label: "OS version", value: row => row.os },
      { label: "Registered user", value: row => row.user },
      { label: "Agent version", value: row => row.source_fields?.agent_version },
      { label: "Registration state", value: row => row.source_fields?.registration_state },
      { label: "Vendor", value: row => row.source_fields?.device_vendor },
      { label: "Model", value: row => row.source_fields?.device_model },
      { label: "Last registration (UTC)", value: row => snapshotDate(row.source_fields?.last_registration ?? null) },
    ] : [
      { label: "Name", value: row => row.name }, { label: "Source ID", value: row => row.source_id },
      { label: "OS", value: row => row.os }, { label: "Serial", value: row => row.serial },
      { label: "User", value: row => row.user }, { label: "Last seen (UTC)", value: row => snapshotDate(row.last_seen) },
    ];
  return <>
    <h1>Cyber Governance</h1>
    <button type="button" className="text-button" onClick={onBack}>Back to summary</button>
    <h2 tabIndex={-1} ref={heading}>{sourceNames[summary.source]} records</h2>
    {current?.needsKey && <ModuleKeyDialog onUnlock={refresh} onClose={onBack}/>}
    <ReadAction error={current?.error} refresh={refresh}/>
    {!current && <p role="status">Loading records…</p>}
    {data && <>
      {summary.source !== "INTUNE" && <p>Source-reported values from the latest stored observation. Sensitive details may be withheld.</p>}
      <p role="status">{data.total.toLocaleString()} active records{data.items.length > 0 &&
        ` · Showing ${((data.page - 1) * data.page_size + 1).toLocaleString()}–${((data.page - 1) * data.page_size + data.items.length).toLocaleString()}`}
        {data.total !== summary.active_records && " · Count changed since the summary was opened."}</p>
      {data.items.length ? <div className="governance-scroll"><table aria-label="Source records">
        <thead><tr>{columns.map(column => <th key={column.label} scope="col">{column.label}</th>)}</tr></thead>
        <tbody>{data.items.map((row, i) => <tr key={i}>
          {columns.map((column, index) => index === 0
            ? <th key={column.label} scope="row">{column.value(row) ?? "Not reported"}</th>
            : <td key={column.label}>{column.value(row) ?? "Not reported"}</td>)}
        </tr>)}</tbody>
      </table></div> : <p>{summary.source === "ZSCALER" && data.total === 0 && !summary.last_success_at
        ? "No Zscaler inventory has been collected yet." : "No records on this page."}</p>}
      {(data.page > 1 || data.total > data.page_size) && <nav aria-label="Record pages">
        <button className="button button--secondary" disabled={data.page <= 1} onClick={() => setPage(data.page - 1)}>Previous</button>
        <button className="button button--secondary" disabled={data.page * data.page_size >= data.total} onClick={() => setPage(data.page + 1)}>Next</button>
      </nav>}
    </>}
  </>;
}

export function CyberGovernance({ revision }: { revision: number }) {
  const [inventory, setInventory] = useState(false);
  const [detail, setDetail] = useState<SourceSummary>();
  const [restore, setRestore] = useState<Source>();
  return <section className="governance">
    {inventory ? <>
      <div className="governance-switch"><button type="button" className="button button--secondary"
        onClick={() => setInventory(false)}>View hostname coverage</button></div>
      {detail
        ? <SourceRecords summary={detail} revision={revision} onBack={() => { setRestore(detail.source); setDetail(undefined); }}/>
        : <SourceTable revision={revision} restore={restore} onOpen={setDetail}/>}
    </> : <>
      <HostnameWorksheet revision={revision}/>
      <button type="button" className="text-button governance-switch--subtle"
        onClick={() => setInventory(true)}>View source inventory and sync status</button>
    </>}
  </section>;
}
