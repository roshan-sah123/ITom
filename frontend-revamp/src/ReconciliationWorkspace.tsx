import { useState } from "react";
import { PhaseOnePanel } from "./PhaseOnePanel";
import { EndpointPilot } from "./EndpointPilotPanel";

export function ReconciliationWorkspace() {
  const [pilot, setPilot] = useState(false);
  return <><div className="knowledge-tabs" aria-label="Reconciliation scope">
    <button aria-pressed={!pilot} onClick={()=>setPilot(false)}>Phase 1 · Four sources</button>
    <button aria-pressed={pilot} onClick={()=>setPilot(true)}>Two-source pilot</button>
  </div>{pilot ? <EndpointPilot /> : <PhaseOnePanel />}</>;
}
