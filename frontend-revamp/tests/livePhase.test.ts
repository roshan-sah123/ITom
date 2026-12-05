import assert from "node:assert/strict";
import test from "node:test";
import { loadAutomatedPhaseSources, loadLiveSource } from "../src/livePhase.ts";
import { isReconciliationLanding, visibleSnapshotErrors } from "../src/snapshot.ts";

const time = "2026-01-02T00:00:00+00:00";
const row = {source_system:"INTUNE",source_id:"test",name:" pc ",status:"Compliant",attributes:{}};
const page = {page:1,page_size:5000,total:1,total_pages:1,has_next:false,items:[row]};
test("turns complete persisted source records into a timestamped comparison snapshot", async () => {
  const snap = await loadLiveSource("Intune", time, async () => page);
  assert.equal(snap.asOf, "2026-01-02T00:00:00.000Z");
  assert.equal(snap.hosts.get("PC")?.get("test")?.compliance_state, "Compliant");
});
test("a complete empty persisted source is an available empty snapshot", async () => {
  const empty = {page:1,page_size:5000,total:0,total_pages:0,has_next:false,items:[]};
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

test("large persisted sources load subsequent pages concurrently", async () => {
  const pageCount = 3;
  let active = 0;
  let maxActive = 0;
  const read = async (path: string) => {
    const pageNumber = Number(new URL(path, "http://localhost").searchParams.get("page"));
    const id = `test-${pageNumber}`;
    const result = {
      page: pageNumber,
      page_size: 5000,
      total: pageCount * 5000,
      total_pages: pageCount,
      has_next: pageNumber < pageCount,
      items: Array.from({length: 5000}, (_, index) => ({
        ...row,
        source_id: index === 0 ? id : `${id}-${index}`,
        name: `${id}-${index}`,
      })),
    };
    if (pageNumber === 1) return result;
    active += 1;
    maxActive = Math.max(maxActive, active);
    await new Promise(resolve => setTimeout(resolve, 20));
    active -= 1;
    return result;
  };
  const snapshot = await loadLiveSource("Intune", time, read);
  assert.equal(snapshot.hosts.size, 15000);
  assert.ok(maxActive > 1);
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

test("a transient source read retains previously verified persisted evidence", async () => {
  const cached = await loadLiveSource("Intune", "2026-01-01T00:00:00+00:00", async () => page);
  const freshness = {
    sources: {
      INTUNE: {status:"FRESH", last_synchronized_at:time, last_attempt_status:"SUCCESS"},
    },
  };
  const read = async (path: string) => {
    if (path === "/api/v1/system/freshness") return freshness;
    throw new Error("temporary inventory read failure");
  };
  const result = await loadAutomatedPhaseSources(freshness, {Intune: cached}, read);
  assert.equal(result.verified.Intune, cached);
  assert.equal(result.current.Intune, undefined);
  assert.deepEqual(result.uncertain, ["Intune"]);
  assert.match(result.live.Intune, /previous persisted evidence retained/);
});

test("stale persisted snapshots remain evidence but are excluded from scoring", async () => {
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
  assert.equal(result.verified.CrowdStrike?.hosts.size, 1);
  assert.equal(result.current.CrowdStrike, undefined);
  assert.deepEqual(result.uncertain, ["CrowdStrike"]);
  assert.match(result.live.CrowdStrike, /^STALE/);
  assert.match(result.live.CrowdStrike, /persisted evidence retained; excluded from current coverage/);
});

test("fresh status with a failed latest attempt retains historical evidence but is excluded from scoring", async () => {
  const freshness = {
    sources: {
      INTUNE: {status:"FRESH", last_synchronized_at:time, last_attempt_status:"FAILED"},
    },
  };
  const read = async (path: string) => {
    if (path === "/api/v1/system/freshness") return freshness;
    if (path.includes("source_system=INTUNE")) return page;
    throw new Error("unavailable");
  };
  const result = await loadAutomatedPhaseSources(freshness, {}, read);
  assert.equal(result.verified.Intune?.hosts.size, 1);
  assert.equal(result.current.Intune, undefined);
  assert.deepEqual(result.uncertain, ["Intune"]);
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
  assert.equal(isReconciliationLanding("", false, "/dex-reconciliation"), true);
  assert.equal(isReconciliationLanding("", false, "/dex-reconciliation/"), true);
});
