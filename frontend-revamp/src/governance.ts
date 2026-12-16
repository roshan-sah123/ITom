export type Source = "INTUNE" | "IVANTI" | "CROWDSTRIKE" | "ZSCALER";
export const sourceNames: Record<Source, string> = {
  INTUNE: "Microsoft Intune", IVANTI: "Ivanti", CROWDSTRIKE: "CrowdStrike", ZSCALER: "Zscaler",
};
export type SourceSummary = {
  source: Source; active_records: number; last_success_at: string | null; last_attempt_status: string | null;
};
export type RecordPage = {
  items: {
    name: string | null; source_id: string | null; os: string | null; serial: string | null;
    user: string | null; last_seen: string | null;
    source_fields?: {
      device_name?: string; display_name?: string; type?: string; system_type?: string;
      owner_email?: string; primary_owner_email?: string; patch_compliance_pct?: number;
      compliance_status?: string; agent_version?: string; product_type_desc?: string; email?: string;
      registration_state?: string; device_vendor?: string; device_model?: string; last_registration?: string;
    };
  }[];
  total: number; page: number; page_size: number;
};
export function recordsPath(source: Source, page: number) {
  return `/governance/records?source=${source}&page=${page}&page_size=25`;
}
export function snapshotDate(value: string | null) {
  if (!value || !Number.isFinite(Date.parse(value))) return "Not reported";
  return new Date(value).toISOString().slice(0, 16).replace("T", " ") + " UTC";
}
export const summaryColumns = ["Source", "Active records", "Last successful sync (UTC)", "Latest attempt"];
export function summaryCsvRows(sources: SourceSummary[]) {
  return sources.map(row => [sourceNames[row.source], String(row.active_records), row.last_success_at ?? "", row.last_attempt_status ?? ""]);
}

export type CoveragePlatform = "crowdstrike" | "ivanti" | "intune" | "zscaler";
export const coveragePlatforms: [CoveragePlatform, string][] = [
  ["crowdstrike", "CrowdStrike"], ["ivanti", "Ivanti"], ["intune", "Intune"], ["zscaler", "Zscaler"],
];
export type CoverageItem = Record<CoveragePlatform, boolean> & {
  name: string; os?: string; serial?: string;
  last_signed_in_user?: string; last_seen?: string; user_email?: string; device_type?: string;
  workstation_subtype?: string;
};
export const hostnameColumns = ["Hostname", ...coveragePlatforms.map(([, label]) => `In ${label}`)];
const presence = (row: CoverageItem) => coveragePlatforms.map(([key]) => row[key] ? "Yes" : "No");
export function platformLabel(row: CoverageItem) {
  const present = coveragePlatforms.filter(([key]) => row[key]).map(([, label]) => label);
  return present.length === coveragePlatforms.length ? "All 4 sources"
    : present.length === 1 ? `${present[0]} only` : present.join(", ");
}
export const masterColumns = [...hostnameColumns, "Device type", "Workstation subtype", "OS version",
  "Platform", "Device last seen (UTC)", "Last signed-in user", "User email", "Serial number", "Agent status"];
export function masterDetailValues(row: CoverageItem) {
  return [row.device_type ?? "", row.workstation_subtype ?? "", row.os ?? "", platformLabel(row),
    row.last_seen ?? "", row.last_signed_in_user ?? "", row.user_email ?? "", row.serial ?? "", "Not reported"];
}
export function masterCsvRows(items: CoverageItem[]) {
  return items.map(row => [row.name, ...presence(row), ...masterDetailValues(row)]);
}
export const coverageColumns = [...hostnameColumns, "OS version",
  "Device type", "User email", "Serial number", "Last signed-in user", "Device last seen (UTC)"];
export function coverageCsvRows(items: CoverageItem[], includeDetails = true) {
  return items.map(row => {
    const coverage = [row.name, ...presence(row)];
    return includeDetails ? [...coverage, row.os ?? "", row.device_type ?? "", row.user_email ?? "",
      row.serial ?? "", row.last_signed_in_user ?? "", row.last_seen ?? ""] : coverage;
  });
}
