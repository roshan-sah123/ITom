import { parsePilotSnapshot, type PilotSnapshot } from "./endpointPilot.ts";

export const sources = ["Intune", "Ivanti", "CrowdStrike", "Zscaler"] as const;
export type Source = typeof sources[number];
export function sourceOf(input: unknown): Source {
  if (typeof input === "object" && input && "source" in input) {
    const source = sources.find(s => s === input.source);
    if (source) return source;
  }
  throw new Error("Expected an Intune, Ivanti, CrowdStrike or Zscaler snapshot.");
}
export function readPhaseFile(input: unknown) {
  return parsePilotSnapshot(input, sourceOf(input));
}
export type Snapshots = Partial<Record<Source, PilotSnapshot>>;
export type EvidenceStatus = "Fresh" | "Stale" | "Unavailable" | "Unknown";
export function evidenceStatus(
  reported: string | undefined,
  snapshotAvailable: boolean,
  uncertain: boolean,
): EvidenceStatus {
  const normalized = reported?.trim().toUpperCase() ?? "";
  if (snapshotAvailable && (uncertain || normalized.startsWith("STALE"))) return "Stale";
  if (snapshotAvailable && normalized.startsWith("FRESH")) return "Fresh";
  if (normalized.startsWith("UNAVAILABLE") || normalized.includes("INCOMPLETE")) return "Unavailable";
  return "Unknown";
}
export function phaseKpis(
  rows: ReturnType<typeof phaseMatrix>,
  snapshots: Snapshots,
  scoredRows = rows,
  scoredSnapshots = snapshots,
) {
  const complete = sources.every(s => scoredSnapshots[s] !== undefined);
  const covered = scoredRows.filter(r => r.count === sources.length).length;
  return {
    observed: sources.some(s => snapshots[s] !== undefined) ? rows.length : null,
    covered: complete ? covered : null,
    only: complete ? scoredRows.filter(r => r.count === 1).length : null,
    percent: complete && scoredRows.length ? 100 * covered / scoredRows.length : null,
  };
}
export function phaseMatrix(snapshots: Snapshots, uncertain = new Set<Source>()) {
  const names = new Set(sources.flatMap(s => [...(snapshots[s]?.hosts.keys() ?? [])]));
  return [...names].sort().map(hostname => {
    const states = sources.map(s => {
      if (!snapshots[s]) return "Unknown";
      if (snapshots[s].hosts.has(hostname)) return uncertain.has(s) ? "Yes (stale)" : "Yes";
      return uncertain.has(s) ? "Unknown" : "No";
    });
    const missing = sources.filter((_, i) => states[i] === "No");
    const incomplete = states.includes("Unknown");
    const delta = missing.length ? `Missing ${missing.join(", ")}${incomplete ? " · incomplete evidence" : ""}`
      : incomplete ? "Incomplete evidence" : "Present in all four";
    return {hostname, states, count: states.filter(s => s.startsWith("Yes")).length,
      delta};
  });
}
