import { parsePilotSnapshot } from "./endpointPilot.ts";
import { sources, type Snapshots, type Source } from "./phaseOne.ts";

function object(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

export async function loadLiveSource(source: Source, timestamp: string, read: (path: string) => Promise<unknown>) {
  const asOf = new Date(timestamp).toISOString();
  const devices = [];
  const seen = new Set<string>();
  const pageSize = 5000;
  const readPage = async (page: number) => {
    return read(`/api/v1/cmdb/reconciliation?source_system=${source.toUpperCase()}&page_size=${pageSize}&page=${page}`);
  };
  const first = await readPage(1);
  if (!object(first) || first.page !== 1 || first.page_size !== pageSize || !Array.isArray(first.items) ||
      typeof first.total !== "number" || !Number.isInteger(first.total) || first.total < 0 || first.total > 50000 ||
      first.total_pages !== Math.ceil(first.total / pageSize) ||
      first.has_next !== (first.total_pages > 1) || first.items.length !== Math.min(pageSize, first.total))
    throw new Error("Incomplete CMDB page");
  const total = first.total;
  const totalPages = first.total_pages;
  const pages: unknown[] = [first];
  for (let start = 2; start <= totalPages; start += 4) {
    const end = Math.min(start + 3, totalPages);
    const batch = await Promise.all(Array.from({length:end-start+1}, (_, index) => readPage(start + index)));
    pages.push(...batch);
  }
  for (let index = 0; index < pages.length; index++) {
    const page = index + 1;
    const data = pages[index];
    if (!object(data) || data.page !== page || data.page_size !== pageSize || !Array.isArray(data.items) ||
        data.total !== total || data.total_pages !== Math.ceil(total / pageSize) ||
        data.has_next !== (page < data.total_pages) ||
        data.items.length !== Math.min(pageSize, total - (page - 1) * pageSize))
      throw new Error("Incomplete CMDB page");
    for (const ci of data.items) {
      if (!object(ci) || ci.source_system !== source.toUpperCase() || ci.is_active === false ||
          typeof ci.source_id !== "string" || seen.has(ci.source_id.trim())) throw new Error("Invalid CMDB identity");
      seen.add(ci.source_id.trim());
      const a = object(ci.attributes) ? ci.attributes : {};
      devices.push({id: ci.source_id, hostname: ci.name, os_version:ci.operating_system, serial_number:ci.serial_number,
        agent_version:a.agent_version, last_seen:source === "Intune" ? a.last_sync_date_time : a.last_seen,
        associated_user:a.user_principal_name, compliance_state:a.raw_compliance_state ?? ci.status,
        host_status:a.host_status, registered_user:a.registered_user, registration_state:a.registration_state});
    }
  }
  if (seen.size !== total) throw new Error("Incomplete CMDB page");
  return parsePilotSnapshot({source,asOf,devices}, source);
}

export async function loadAutomatedPhaseSources(
  body: unknown,
  cache: Snapshots,
  read: (path: string) => Promise<unknown>,
): Promise<{live: Record<string, string>; verified: Snapshots; current: Snapshots; uncertain: Source[]}> {
  if (!body || typeof body !== "object" || !("sources" in body) ||
      !body.sources || typeof body.sources !== "object" || Array.isArray(body.sources)) {
    throw new Error("Staging freshness unavailable");
  }
  const entries = body.sources as Record<string, unknown>;
  const live: Record<string, string> = {};
  const verified: Snapshots = {};
  const current: Snapshots = {};
  const uncertain: Source[] = [];
  await Promise.all(sources.map(async (source) => {
    const entry = entries[source.toUpperCase()];
    if (entry === undefined) return;
    if (!entry || typeof entry !== "object") {
      live[source] = "Unavailable";
      return;
    }
    const statusEntry = entry as Record<string, unknown>;
    if (typeof statusEntry.status !== "string") {
      live[source] = "Unavailable";
      return;
    }
    let text = `${statusEntry.status} · last sync: ${typeof statusEntry.last_synchronized_at === "string"
      ? statusEntry.last_synchronized_at : "never"}`;
    if (typeof statusEntry.last_attempt_status === "string") {
      text += ` · last attempt: ${statusEntry.last_attempt_status}`;
    }
    live[source] = text;
    if (!["FRESH", "STALE"].includes(statusEntry.status) ||
        typeof statusEntry.last_synchronized_at !== "string") return;
    const isCurrent = statusEntry.status === "FRESH" && statusEntry.last_attempt_status === "SUCCESS";
    if (!isCurrent) uncertain.push(source);
    try {
      const timestamp = statusEntry.last_synchronized_at;
      const cached = cache[source];
      if (cached && cached.asOf === new Date(timestamp).toISOString()) {
        verified[source] = cached;
        if (isCurrent) current[source] = cached;
        return;
      }
      const snapshot = await loadLiveSource(source, timestamp, read);
      const fresh = await read("/api/v1/system/freshness");
      if (!fresh || typeof fresh !== "object" || !("sources" in fresh) ||
          !fresh.sources || typeof fresh.sources !== "object" || Array.isArray(fresh.sources)) {
        throw new Error("Freshness changed");
      }
      const after = (fresh.sources as Record<string, unknown>)[source.toUpperCase()];
      if (!after || typeof after !== "object") throw new Error("Freshness changed");
      const afterEntry = after as Record<string, unknown>;
      if (afterEntry.last_synchronized_at !== timestamp ||
          !["FRESH", "STALE"].includes(String(afterEntry.status))) {
        throw new Error("Freshness changed");
      }
      verified[source] = snapshot;
      if (afterEntry.status === "FRESH" && afterEntry.last_attempt_status === "SUCCESS") {
        current[source] = snapshot;
      }
      else if (isCurrent) {
        uncertain.push(source);
      }
      if (!isCurrent || afterEntry.status !== "FRESH" || afterEntry.last_attempt_status !== "SUCCESS") {
        live[source] += " · persisted evidence retained; excluded from current coverage";
      }
    } catch {
      live[source] += " · inventory read incomplete; excluded from current coverage";
    }
  }));
  for (const source of sources) {
    const retained = cache[source];
    if (retained && !verified[source]) {
      verified[source] = retained;
      if (!uncertain.includes(source)) uncertain.push(source);
      live[source] = `${live[source] ?? "Unavailable"} · previous persisted evidence retained; excluded from current coverage`;
    }
  }
  return {live, verified, current, uncertain};
}
