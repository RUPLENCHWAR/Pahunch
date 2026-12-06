import { HashRouter, Route, Routes } from "react-router-dom";
import { NewOrder } from "./pages/NewOrder";

import { Layout } from "./components/Layout";
import { Empty } from "./components/ui";
import { LiveProvider } from "./lib/live";
import { Approvals } from "./pages/Approvals";
import { DeliveryDetail } from "./pages/DeliveryDetail";
import { History } from "./pages/History";
import { Metrics } from "./pages/Metrics";
import { Overview } from "./pages/Overview";
import { Policies } from "./pages/Policies";
import { Reconciliation } from "./pages/Reconciliation";
import { TimelinePage } from "./pages/TimelinePage";

export default function App() {
  return (
    <LiveProvider>
      <HashRouter>
        <Routes>
          <Route element={<Layout />}>
            <Route index element={<Overview />} />
            <Route path="approvals" element={<Approvals />} />
            <Route path="orders/new" element={<NewOrder />} />
            <Route path="timeline" element={<TimelinePage />} />
            <Route path="deliveries" element={<History />} />
            <Route path="deliveries/:id" element={<DeliveryDetail />} />
            <Route path="reconciliation" element={<Reconciliation />} />
            <Route path="metrics" element={<Metrics />} />
            <Route path="policies" element={<Policies />} />
            <Route path="*" element={<Empty title="Page not found">Use the menu on the left.</Empty>} />
          </Route>
        </Routes>
      </HashRouter>
    </LiveProvider>
  );
}
