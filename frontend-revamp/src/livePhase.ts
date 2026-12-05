import { parsePilotSnapshot } from "./endpointPilot.ts";
import { sources, type Snapshots, type Source } from "./phaseOne.ts";

function object(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

export async function loadLiveSource(source: Source, timestamp: string, read: (path: string) => Promise<unknown>) {
  const asOf = new Date(timestamp).toISOString();
  const devices = [];
  const seen = new Set<string>();
  let total: number | undefined;
  for (let page = 1; page <= 500; page++) {
    const data = await read(`/api/v1/cmdb/cis?source_system=${source.toUpperCase()}&page_size=100&page=${page}`);
    if (!object(data) || data.page !== page || data.page_size !== 100 || !Array.isArray(data.items) ||
        typeof data.total !== "number" || !Number.isInteger(data.total) || data.total < 0 || data.total > 50000 ||
        (total !== undefined && total !== data.total) || data.total_pages !== Math.ceil(data.total / 100) ||
        data.has_next !== (page < data.total_pages) || data.items.length !== Math.min(100, data.total - seen.size))
      throw new Error("Incomplete CMDB page");
    total = data.total;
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
    if (!data.has_next && seen.size === total) return parsePilotSnapshot({source,asOf,devices}, source);
  }
  throw new Error("CMDB page limit exceeded");
}

export async function loadAutomatedPhaseSources(
  body: unknown,
  cache: Snapshots,
  read: (path: string) => Promise<unknown>,
): Promise<{live: Record<string, string>; verified: Snapshots}> {
  if (!body || typeof body !== "object" || !("sources" in body) ||
      !body.sources || typeof body.sources !== "object" || Array.isArray(body.sources)) {
    throw new Error("Staging freshness unavailable");
  }
  const entries = body.sources as Record<string, unknown>;
  const live: Record<string, string> = {};
  const verified: Snapshots = {};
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
    if (!["FRESH", "STALE"].includes(statusEntry.status) || typeof statusEntry.last_synchronized_at !== "string" ||
        (typeof statusEntry.last_attempt_status === "string" && statusEntry.last_attempt_status !== "SUCCESS")) return;
    try {
      const timestamp = statusEntry.last_synchronized_at;
      const cached = cache[source];
      if (cached && cached.asOf === new Date(timestamp).toISOString()) {
        verified[source] = cached;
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
      if (afterEntry.last_synchronized_at !== timestamp || !["FRESH", "STALE"].includes(String(afterEntry.status)) ||
          (typeof afterEntry.last_attempt_status === "string" && afterEntry.last_attempt_status !== "SUCCESS")) {
        throw new Error("Freshness changed");
      }
      verified[source] = snapshot;
    } catch {
      live[source] += " · inventory read incomplete; excluded from current coverage";
    }
  }));
  return {live, verified};
}
