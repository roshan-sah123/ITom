import { createRoot } from "react-dom/client";
import { ReconciliationWorkspace } from "./ReconciliationWorkspace";
import "./index.css";

const staging = ["localhost", "127.0.0.1"].includes(location.hostname) && location.port === "8081";
createRoot(document.getElementById("root")!).render(staging ?
  <div className="pilot-preview-frame">
    <header className="pilot-preview-brand"><img src="/coforge-logo.png" alt="Coforge" />
      <a href="/">ITOM portal</a><span aria-hidden="true"> / </span><strong>Digital Workspace</strong></header>
    <main><ReconciliationWorkspace /></main>
  </div>
  : <p>This preview is available only on the local staging portal.</p>);
