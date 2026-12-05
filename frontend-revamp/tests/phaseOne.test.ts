import assert from "node:assert/strict";
import test from "node:test";
import { phaseMatrix, phaseKpis, readPhaseFile } from "../src/phaseOne.ts";
test("available feeds show confirmed gaps even when other feeds are deferred", () => {
  const asOf = "2026-01-01T12:00:00Z";
  const snapshots = {
    Intune: readPhaseFile({source:"Intune", asOf, devices:[{id:"i", hostname:" pc-a "}]}),
    Zscaler: readPhaseFile({source:"Zscaler", asOf, devices:[{id:"z", hostname:"pc-b"}]}),
  };
  const rows = phaseMatrix(snapshots);
  assert.deepEqual(rows.map(r => [r.hostname, r.delta]), [
    ["PC-A", "Missing Zscaler · incomplete evidence"],
    ["PC-B", "Missing Intune · incomplete evidence"],
  ]);
  assert.deepEqual(phaseKpis(rows, snapshots), {observed:2, covered:null, only:null, percent:null});
});
test("unknown source does not establish a four-source gap; complete empty source does", () => {
  const file = (source: string, devices: object[]) => ({ source, asOf: "2026-01-01T12:00:00Z", devices });
  const intune = readPhaseFile(file("Intune", [{id:"i",hostname:" a "}]));
  const ivanti = readPhaseFile(file("Ivanti", [{id:"n",hostname:"A"}]));
  const falcon = readPhaseFile(file("CrowdStrike", [{id:"f",hostname:"a"}]));
  const initial = {Intune:intune, Ivanti:ivanti, CrowdStrike:falcon};
  assert.deepEqual(phaseMatrix(initial)[0], {hostname:"A", states:["Yes","Yes","Yes","Unknown"], count:3, delta:"Incomplete evidence"});
  const full = {...initial, Zscaler:readPhaseFile(file("Zscaler", []))};
  assert.equal(phaseMatrix(full)[0].delta,"Missing Zscaler");
  assert.deepEqual(phaseKpis(phaseMatrix(full), full), {observed:1,covered:0,only:0,percent:0});
  assert.deepEqual(phaseKpis(phaseMatrix(initial), initial), {observed:1,covered:null,only:null,percent:null});
  assert.deepEqual(phaseKpis([], {}), {observed:null,covered:null,only:null,percent:null});
  assert.throws(() => readPhaseFile(file("Other", [])));
});
