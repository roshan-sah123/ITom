import assert from "node:assert/strict";
import test from "node:test";
import { coverageColumns, coverageCsvRows, coveragePercent, inventoryQuery, lastSeenLabel, masterDetailValues, recordsPath,
  scopePlatforms, snapshotDate, summaryCsvRows } from "../src/governance.ts";
test("record pages use the selected native source", () => {
  assert.equal(recordsPath("IVANTI", 2), "/governance/records?source=IVANTI&page=2&page_size=25");
});

test("export contains only source aggregates, preserving zero and unknown timestamps", () => {
  assert.deepEqual(summaryCsvRows([
    { source: "INTUNE", active_records: 0, last_success_at: null, last_attempt_status: "FAILED" },
  ]), [["Microsoft Intune", "0", "", "FAILED"]]);
  assert.equal(snapshotDate(null), "Not reported");
  assert.equal(snapshotDate("invalid"), "Not reported");
  assert.equal(snapshotDate("2026-01-03T22:04:00Z"), "2026-01-03 22:04 UTC");
});

test("source inventory CSV includes all four platform flags, email, device type and operating system", () => {
  assert.deepEqual(coverageColumns, ["Hostname", "In CrowdStrike", "In Ivanti", "In Intune", "In Zscaler",
    "OS version", "Device type", "User email", "Serial number", "Last signed-in user", "Device last seen (UTC)"]);
  assert.deepEqual(coverageCsvRows([{ name: "HOST", crowdstrike: true, ivanti: false, intune: true, zscaler: false,
    os: "Windows", device_type: "Server", user_email: "user@example.test" }]), [
    ["HOST", "Yes", "No", "Yes", "No", "Windows", "Server", "user@example.test", "", "", ""],
  ]);
});

test("master platform names every reporting source", () => {
  const base = { name: "HOST", crowdstrike: false, ivanti: false, intune: false, zscaler: false };
  assert.equal(masterDetailValues({ ...base, intune: true })[3], "Intune only");
  assert.equal(masterDetailValues({ ...base, crowdstrike: true, zscaler: true })[3], "CrowdStrike, Zscaler");
  assert.equal(masterDetailValues({ name: "HOST", crowdstrike: true, ivanti: true, intune: true, zscaler: true })[3],
    "All 4 sources");
});

test("each scope offers only platform options that can occur within it", () => {
  assert.deepEqual(scopePlatforms("crowdstrike", "reporting"), ["crowdstrike_only", "both", "all_sources"]);
  assert.deepEqual(scopePlatforms("intune", "reporting"), ["intune_only", "all_sources"]);
  assert.deepEqual(scopePlatforms("crowdstrike", "gaps"), ["ivanti_only", "intune_only", "zscaler_only"]);
  assert.deepEqual(scopePlatforms("zscaler", "gaps"), ["crowdstrike_only", "ivanti_only", "intune_only", "both"]);
});

test("inventory queries keep the source scope and drop platform options outside it", () => {
  assert.equal(inventoryQuery("intune", "gaps", { deviceTypes: ["server"], platforms: ["both", "intune_only"], lastSeen: "5" }),
    "filter=missing_intune&platform=both&device_type=server&last_seen=5");
  assert.equal(inventoryQuery("zscaler", "reporting", { deviceTypes: [], platforms: [], lastSeen: "" }), "filter=zscaler");
});

test("last seen reads as today or whole days ago, and missing values stay unreported", () => {
  const now = new Date(2026, 11, 16, 15, 0);
  assert.equal(lastSeenLabel(new Date(2026, 11, 16, 9, 42).toISOString(), now), "Today, 09:42");
  assert.equal(lastSeenLabel(new Date(2026, 11, 15, 23, 0).toISOString(), now), "1 day ago");
  assert.equal(lastSeenLabel(new Date(2026, 11, 12, 16, 0).toISOString(), now), "4 days ago");
  assert.equal(lastSeenLabel(undefined, now), "Not reported");
  assert.equal(lastSeenLabel("not-a-date", now), "Not reported");
  assert.equal(lastSeenLabel(new Date(2026, 11, 17).toISOString(), now), "Not reported");
});

test("coverage is reporting hostnames over distinct master hostnames, rounded down to one decimal", () => {
  assert.equal(coveragePercent(33783, 37370), "90.4%");
  assert.equal(coveragePercent(9999, 10000), "99.9%");
  assert.equal(coveragePercent(10000, 10000), "100.0%");
  assert.equal(coveragePercent(5, 0), null);
});