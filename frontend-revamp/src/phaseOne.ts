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
export function phaseKpis(rows: ReturnType<typeof phaseMatrix>, snapshots: Snapshots) {
  const complete = sources.every(s => snapshots[s] !== undefined);
  const covered = rows.filter(r => r.count === sources.length).length;
  return {
    observed: sources.some(s => snapshots[s] !== undefined) ? rows.length : null,
    covered: complete ? covered : null,
    only: complete ? rows.filter(r => r.count === 1).length : null,
    percent: complete && rows.length ? 100 * covered / rows.length : null,
  };
}
export function phaseMatrix(snapshots: Snapshots) {
  const names = new Set(sources.flatMap(s => [...(snapshots[s]?.hosts.keys() ?? [])]));
  return [...names].sort().map(hostname => {
    const states = sources.map(s => !snapshots[s] ? "Unknown" : snapshots[s].hosts.has(hostname) ? "Yes" : "No");
    const missing = sources.filter((_, i) => states[i] === "No");
    const incomplete = states.includes("Unknown");
    const delta = missing.length ? `Missing ${missing.join(", ")}${incomplete ? " · incomplete evidence" : ""}`
      : incomplete ? "Incomplete evidence" : "Present in all four";
    return {hostname, states, count: states.filter(s => s === "Yes").length,
      delta};
  });
}
