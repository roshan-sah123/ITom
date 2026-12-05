import assert from "node:assert/strict";
import test from "node:test";
import { parsePilotSnapshot, reconcilePilot, summarizePilot } from "../src/endpointPilot.ts";

test("pilot KPIs use inclusive 30-day activity, comparable coverage and unknown evidence", () => {
  const asOf = "2026-03-31T00:00:00Z";
  const cs = parsePilotSnapshot({ source: "CrowdStrike", asOf, devices: [
    { id: "1", hostname: "A", last_seen: "2026-03-01T00:00:00Z" },
    { id: "2", hostname: "B", last_seen: "2026-02-28T23:59:59Z" },
    { id: "3", hostname: "C" },
  ] }, "CrowdStrike");
  const zs = parsePilotSnapshot({ source: "Zscaler", asOf, devices: [{ id: "1", hostname: "A" }] }, "Zscaler");
  assert.deepEqual(summarizePilot(reconcilePilot(cs, zs), true), {
    both: 1, missingCs: 0, missingZs: 2, pct: 100 / 3, active: 1, inactive: 1, unknown: 1,
  });
  assert.equal(summarizePilot(reconcilePilot(cs, null), false).pct, null);
  assert.equal(summarizePilot([], true).pct, null);
});

test("keeps evidence per source identity, including collisions, without inventing fields", () => {
  const devices = [
    { id: "z1", hostname: " pc1 ", registration_state: "Registered", os_version: " Windows 11 ", last_login_user: "wrong-source" },
    { id: "z2", hostname: "PC1", registration_state: "Removed" },
  ];
  const snapshot = parsePilotSnapshot({ source: "Zscaler", asOf: "2026-01-02T00:00:00Z", devices }, "Zscaler");
  assert.deepEqual([...snapshot.hosts.get("PC1")!.values()], [
    { id: "z1", os_version: "Windows 11", registration_state: "Registered" },
    { id: "z2", registration_state: "Removed" },
  ]);
  assert.equal(reconcilePilot(null, snapshot).length, 1);
  assert.throws(() => parsePilotSnapshot({ source: "Zscaler", asOf: snapshot.asOf,
    devices: [devices[0], { ...devices[0], registration_state: "Removed" }] }, "Zscaler"), /conflicting/i);
});

test("normalizes names and distinguishes duplicate rows from distinct source devices", () => {
  const cs = parsePilotSnapshot({ source: "CrowdStrike", asOf: "2026-01-01T00:00:00Z", devices: [
    { hostname: " pc1 ", id: "a" }, { hostname: "PC1", id: "a" }, { hostname: "PC2", id: "b" },
  ] }, "CrowdStrike");
  const zs = parsePilotSnapshot({ source: "Zscaler", asOf: "2026-01-02T00:00:00Z", devices: [
    { hostname: "Pc1", id: "x" },
  ] }, "Zscaler");
  assert.equal(cs.duplicates, 1);
  assert.deepEqual(reconcilePilot(cs, zs).map(r => [r.hostname, r.count, r.zscaler]), [
    ["PC1", 2, "Yes"], ["PC2", 1, "No"],
  ]);
  assert.equal(reconcilePilot(cs, null)[1].zscaler, "Unavailable");
});

test("rejects a wrong source, ambiguous identity or malformed row rather than dropping evidence", () => {
  const data = { source: "Zscaler", asOf: "2026-01-01T00:00:00Z", devices: [{ hostname: "a", id: "1" }] };
  assert.throws(() => parsePilotSnapshot(data, "CrowdStrike"));
  for (const other of [{ hostname: "b", id: "1" }, { hostname: " ", id: "2" }]) {
    assert.throws(() => parsePilotSnapshot({ ...data, devices: [...data.devices, other] }, "Zscaler"));
  }
});
