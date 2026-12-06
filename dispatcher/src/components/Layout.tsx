import { useState } from "react";
import { NavLink, Outlet } from "react-router-dom";

import type { Approval } from "../../../contracts/src/api";
import { post, useResource } from "../lib/api";
import { useLive } from "../lib/live-context";

const NAV = [
  { to: "/", label: "Overview", end: true },
  { to: "/approvals", label: "Approvals" },
  { to: "/orders/new", label: "＋ Orders & partners" },
  { to: "/timeline", label: "Live timeline" },
  { to: "/deliveries", label: "Delivery history" },
  { to: "/reconciliation", label: "Cash reconciliation" },
  { to: "/metrics", label: "Live operations" },
  { to: "/policies", label: "Company policies" },
];

export function Layout() {
  const { connection } = useLive();
  const { result } = useResource<Approval[]>("/api/v1/approvals");
  const pending = result.state === "ready" ? result.data.length : 0;
  const [resetting, setResetting] = useState(false);

  const reset = async () => {
    if (!window.confirm("Reset demo data? Clears every delivery and event; Gupta Stores is closed so Sharma Traders is the active order.")) return;
    setResetting(true);
    try {
      await post("/api/v1/demo/reset?scenario=final_demo");
      window.location.hash = "#/";
      window.location.reload();
    } finally {
      setResetting(false);
    }
  };

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="brand">
          <span className="brand-mark" aria-hidden>P</span>
          <div>
            <div className="brand-name">Pahunch</div>
            <div className="brand-sub">Dispatcher · Indore Central</div>
          </div>
        </div>
        <nav aria-label="Main">
          {NAV.map((n) => (
            <NavLink key={n.to} to={n.to} end={n.end} className={({ isActive }) => `nav-item${isActive ? " active" : ""}`}>
              <span>{n.label}</span>
              {n.to === "/approvals" && pending > 0 && <span className="badge" aria-label={`${pending} pending`}>{pending}</span>}
            </NavLink>
          ))}
        </nav>
        <div className="sidebar-foot">
          <div className={`conn conn-${connection}`} role="status">
            <span className="dot" aria-hidden />
            {connection === "live" ? "Live" : connection === "connecting" ? "Connecting…" : "Offline – retrying"}
          </div>
        </div>
      </aside>
      <div className="main">
        <div className="demo-bar" role="note">
          <strong>Demo mode</strong>
          <span>Sample data for the Sharma Traders scenario. UPI, TMS and claims are sandbox systems – no real money moves.</span>
          <button className="btn btn-ghost btn-sm" onClick={reset} disabled={resetting}>{resetting ? "Resetting…" : "Reset demo data"}</button>
        </div>
        <main className="content">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
