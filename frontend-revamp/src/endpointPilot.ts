export const pilotSources = ["CrowdStrike", "Zscaler"] as const;
export type PilotSource = typeof pilotSources[number];
const commonFields = { os_version: "Operating system", agent_version: "Agent version", last_seen: "Device last seen" };
export const pilotFields = {
  Intune: { ...commonFields, serial_number: "Serial number", associated_user: "Associated user", compliance_state: "Intune compliance" },
  Ivanti: { ...commonFields, serial_number: "Serial number", discovery_type: "Discovery type" },
  CrowdStrike: { ...commonFields, serial_number: "Serial number", last_login_user: "Last login user", host_status: "Falcon host status" },
  Zscaler: { ...commonFields, registered_user: "Client Connector user", registration_state: "Registration state", tunnel_version: "Tunnel version" },
};
type Evidence = { id: string } & Record<string, string>;
export type PilotSnapshot = { asOf: string; hosts: Map<string, Map<string, Evidence>>; duplicates: number };

function record(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

export function parsePilotSnapshot(data: unknown, source: keyof typeof pilotFields): PilotSnapshot {
  if (!record(data) || data.source !== source || typeof data.asOf !== "string" ||
      !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z$/.test(data.asOf) ||
      !Number.isFinite(Date.parse(data.asOf)) || !Array.isArray(data.devices) || data.devices.length > 50000)
    throw new Error("Expected a complete source snapshot with a UTC timestamp and up to 50,000 devices.");
  const hosts: PilotSnapshot["hosts"] = new Map();
  const seen = new Map<string, string>();
  let duplicates = 0;
  for (const row of data.devices) {
    if (!record(row) || typeof row.hostname !== "string" || typeof row.id !== "string" ||
        !row.hostname.trim() || !row.id.trim() || row.hostname.length > 255 || row.id.length > 256)
      throw new Error("Each device needs a non-empty hostname and source ID.");
    const hostname = row.hostname.trim().toUpperCase();
    const id = row.id.trim();
    if (seen.has(id) && seen.get(id) !== hostname) throw new Error("One source ID has conflicting hostnames.");
    const evidence: Evidence = { id };
    for (const key of Object.keys(pilotFields[source])) {
      const value = row[key];
      if (value == null || value === "") continue;
      if (typeof value !== "string" || value.length > 512) throw new Error(`Invalid ${key} value.`);
      if (value.trim()) evidence[key] = value.trim();
    }
    if (seen.has(id)) {
      const prior = hosts.get(hostname)!.get(id)!;
      if (Object.keys(pilotFields[source]).some(k => prior[k] !== evidence[k])) throw new Error("One source ID has conflicting device details.");
      duplicates++;
      continue;
    }
    seen.set(id, hostname);
    if (!hosts.has(hostname)) hosts.set(hostname, new Map());
    hosts.get(hostname)!.set(id, evidence);
  }
  return { asOf: data.asOf, hosts, duplicates };
}

export function reconcilePilot(cs: PilotSnapshot | null, zs: PilotSnapshot | null) {
  const names = new Set([...(cs?.hosts.keys() ?? []), ...(zs?.hosts.keys() ?? [])]);
  const presence = (s: PilotSnapshot | null, host: string) => !s ? "Unavailable" : s.hosts.has(host) ? "Yes" : "No";
  const asOf = Math.max(...[cs, zs].flatMap(s => s ? [Date.parse(s.asOf)] : []));
  return [...names].sort().map(hostname => {
    const ages = [cs, zs].flatMap(s => [...(s?.hosts.get(hostname)?.values() ?? [])].map(record => {
      const seen = Date.parse(record.last_seen);
      return seen <= Date.parse(s!.asOf) ? asOf - seen : NaN;
    }));
    const activity = ages.some(age => age <= 30 * 86400000) ? "Active" :
      ages.every(Number.isFinite) && cs && zs ? "Inactive" : "Unknown";
    return {
    hostname, crowdstrike: presence(cs, hostname), zscaler: presence(zs, hostname),
    count: Number(cs?.hosts.has(hostname) ?? false) + Number(zs?.hosts.has(hostname) ?? false),
    activity, delta: !cs || !zs ? "Source unavailable" : !cs.hosts.has(hostname) ? "Missing CrowdStrike" :
      !zs.hosts.has(hostname) ? "Missing Zscaler" : "Present in both",
  }; });
}

export function summarizePilot(rows: ReturnType<typeof reconcilePilot>, comparable: boolean) {
  const both = rows.filter(r => r.count === 2).length;
  return { both: comparable ? both : null,
    missingCs: comparable ? rows.filter(r => r.crowdstrike === "No").length : null,
    missingZs: comparable ? rows.filter(r => r.zscaler === "No").length : null,
    pct: comparable && rows.length ? both * 100 / rows.length : null,
    active: rows.filter(r => r.activity === "Active").length,
    inactive: rows.filter(r => r.activity === "Inactive").length,
    unknown: rows.filter(r => r.activity === "Unknown").length };
}
