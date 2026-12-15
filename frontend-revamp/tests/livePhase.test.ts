import assert from "node:assert/strict";
import test from "node:test";
import { loadAutomatedPhaseSources, loadLiveSource } from "../src/livePhase.ts";
import { isReconciliationLanding, visibleSnapshotErrors } from "../src/snapshot.ts";

const time = "2026-01-02T00:00:00+00:00";
const row = {source_system:"INTUNE",source_id:"test",name:" pc ",status:"Compliant",attributes:{}};
const page = {page:1,page_size:100,total:1,total_pages:1,has_next:false,items:[row]};
test("turns complete persisted source records into a timestamped comparison snapshot", async () => {
  const snap = await loadLiveSource("Intune", time, async () => page);
  assert.equal(snap.asOf, "2026-01-02T00:00:00.000Z");
  assert.equal(snap.hosts.get("PC")?.get("test")?.compliance_state, "Compliant");
});
test("a complete empty persisted source is an available empty snapshot", async () => {
  const empty = {page:1,page_size:100,total:0,total_pages:0,has_next:false,items:[]};
  const snap = await loadLiveSource("Intune", time, async () => empty);
  assert.equal(snap.hosts.size, 0);
  assert.equal(snap.duplicates, 0);
});
test("partial data, empty success, foreign or duplicate identities never establish absence", async () => {
  for (const bad of [{...page,total:2},
    {...page,items:[{...row,source_system:"OTHER"}]}, {...page,total:2,items:[row,row]}]) {
    await assert.rejects(loadLiveSource("Intune", time, async () => bad));
  }
});

test("one failed source inventory does not hide other fresh source snapshots", async () => {
  const freshness = {
    sources: {
      INTUNE: {status:"FRESH", last_synchronized_at:time, last_attempt_status:"SUCCESS"},
      CROWDSTRIKE: {status:"FRESH", last_synchronized_at:time, last_attempt_status:"SUCCESS"},
      IVANTI: {status:"FRESH", last_synchronized_at:time, last_attempt_status:"SUCCESS"},
    },
  };
  const read = async (path: string) => {
    if (path === "/api/v1/system/freshness") return freshness;
    if (path.includes("source_system=INTUNE")) return page;
    if (path.includes("source_system=CROWDSTRIKE")) return {
      ...page,
      items:[{...row,source_system:"CROWDSTRIKE",source_id:"falcon",name:" falcon "}],
    };
    throw new Error("SolarWinds or unavailable route");
  };
  const result = await loadAutomatedPhaseSources(freshness, {}, read);
  assert.equal(result.verified.Intune?.hosts.size, 1);
  assert.equal(result.verified.CrowdStrike?.hosts.size, 1);
  assert.equal(result.verified.Ivanti, undefined);
  assert.match(result.live.Ivanti, /inventory read incomplete/);
});

test("stale persisted source snapshots are excluded from reconciliation", async () => {
  const freshness = {
    sources: {
      CROWDSTRIKE: {status:"STALE", last_synchronized_at:time, last_attempt_status:"FAILED"},
    },
  };
  const read = async (path: string) => {
    if (path === "/api/v1/system/freshness") return freshness;
    if (path.includes("source_system=CROWDSTRIKE")) return {
      ...page,
      items:[{...row,source_system:"CROWDSTRIKE",source_id:"falcon",name:" falcon "}],
    };
    throw new Error("unavailable");
  };
  const result = await loadAutomatedPhaseSources(freshness, {}, read);
  assert.equal(result.verified.CrowdStrike, undefined);
  assert.match(result.live.CrowdStrike, /^STALE/);
});

test("fresh status with a failed latest attempt is excluded from reconciliation", async () => {
  const freshness = {
    sources: {
      INTUNE: {status:"FRESH", last_synchronized_at:time, last_attempt_status:"FAILED"},
    },
  };
  const read = async (path: string) => {
    if (path === "/api/v1/system/freshness") return freshness;
    throw new Error("snapshot read must not run after failed sync");
  };
  const result = await loadAutomatedPhaseSources(freshness, {}, read);
  assert.equal(result.verified.Intune, undefined);
  assert.match(result.live.Intune, /last attempt: FAILED/);
});

test("endpoint reconciliation hides unrelated SolarWinds snapshot failures", () => {
  assert.deepEqual(
    visibleSnapshotErrors(["solarwinds", "groups", "freshness"], true),
    ["freshness"],
  );
  assert.deepEqual(
    visibleSnapshotErrors(["solarwinds", "groups", "freshness"], false),
    ["solarwinds", "groups", "freshness"],
  );
});

test("public default-port URLs recognize the reconciliation deep link", () => {
  assert.equal(isReconciliationLanding("#dex-reconciliation"), true);
  assert.equal(isReconciliationLanding("", false), false);
  assert.equal(isReconciliationLanding("", true), true);
});
