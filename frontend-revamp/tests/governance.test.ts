import assert from "node:assert/strict";
import test from "node:test";
import { coverageColumns, coverageCsvRows, masterDetailValues, recordsPath, snapshotDate, summaryCsvRows } from "../src/governance.ts";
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
