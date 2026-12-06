import { useMemo, useState } from "react";
import { Link } from "react-router-dom";

import { formatInr, type Driver } from "../../../contracts/src/api";
import { Card, ErrorBox, Field, Loading, PageHeader, Pill } from "../components/ui";
import { errorMessage, post, useResource } from "../lib/api";

type Customer = { id: string; name: string; aliases: string[]; city: string; credit_limit_paise: number; outstanding_paise: number };
type Product = { sku: string; name: string; unit: string; unit_price_paise: number };
type OrderRow = { id: string; code: string; status: string; stop_seq: number; customer_name: string; driver_id: string; driver_name: string; qty: number; unit: string; invoice_paise: number };
const LANGS: [string, string][] = [["hinglish", "Hinglish"], ["hi-IN", "Hindi"], ["en-IN", "English"], ["mr-IN", "Marathi"], ["gu-IN", "Gujarati"]];
type Created = { id: string; code: string; stop_seq: number; customer_name: string; invoice_paise: number; ordered_qty: number };

/** Order Service: the dispatcher adds a delivery during the day; it appears on the driver's phone within seconds. */
export function NewOrder() {
  const customers = useResource<Customer[]>("/api/v1/customers");
  const products = useResource<Product[]>("/api/v1/products");
  const drivers = useResource<Driver[]>("/api/v1/drivers");
  const orders = useResource<OrderRow[]>("/api/v1/orders");
  const [busy, setBusy] = useState<string | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  const [nd, setNd] = useState({ name: "", phone: "", preferred_language: "hinglish", vehicle_number: "", vehicle_type: "" });
  const [ndMsg, setNdMsg] = useState<string | null>(null);
  const [ns, setNs] = useState({ name: "", owner: "", city: "Indore", phone: "", credit_limit_rupees: 50000 });
  const [nsMsg, setNsMsg] = useState<string | null>(null);
  const [np, setNp] = useState({ name: "", unit: "carton", price_rupees: 500 });
  const [npMsg, setNpMsg] = useState<string | null>(null);
  const [customerId, setCustomerId] = useState("");
  const [driverId, setDriverId] = useState("");
  const [sku, setSku] = useState("");
  const [qty, setQty] = useState(10);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [created, setCreated] = useState<Created[]>([]);

  // Defaults are derived (no effect): team shop Madhuban Traders, first driver, atta.
  const cl = customers.result.state === "ready" ? customers.result.data : [];
  const dl = drivers.result.state === "ready" ? drivers.result.data : [];
  const pl = products.result.state === "ready" ? products.result.data : [];
  const cId = customerId || (cl.find((c) => c.name === "Madhuban Traders") ?? cl[0])?.id || "";
  const dId = driverId || dl[0]?.id || "";
  const sk = sku || (pl.find((p) => p.sku === "ATTA10") ?? pl[0])?.sku || "";

  const product = useMemo(() => products.result.state === "ready" ? products.result.data.find((p) => p.sku === sk) : undefined, [products.result, sk]);
  const customer = customers.result.state === "ready" ? customers.result.data.find((c) => c.id === cId) : undefined;

  if (customers.result.state === "loading" || products.result.state === "loading" || drivers.result.state === "loading") return <Loading />;
  for (const r of [customers.result, products.result, drivers.result]) if (r.state === "error") return <ErrorBox message={r.message} />;
  if (customers.result.state !== "ready" || products.result.state !== "ready" || drivers.result.state !== "ready") return null;

  const submit = async () => {
    if (!cId || !dId || !sk || !(qty > 0)) { setError("Choose a shop, a driver, a product and a quantity above 0."); return; }
    setSaving(true); setError(null);
    try {
      const o = await post<Created>("/api/v1/orders", { customer_id: cId, driver_id: dId, sku: sk, qty });
      setCreated((c) => [o, ...c]);
      orders.reload();
    } catch (e) { setError(errorMessage(e)); }
    finally { setSaving(false); }
  };

  const reassign = async (orderId: string, driverId: string) => {
    setBusy(orderId); setListError(null);
    try { await post(`/api/v1/orders/${orderId}/assign`, { driver_id: driverId }); orders.reload(); }
    catch (e) { setListError(errorMessage(e)); }
    finally { setBusy(null); }
  };
  const addDriver = async () => {
    if (nd.name.trim().length < 2 || nd.phone.trim().length < 6) { setNdMsg("Enter a name and a phone number."); return; }
    try {
      const d = await post<Driver>("/api/v1/drivers", { ...nd, vehicle_number: nd.vehicle_number || null, vehicle_type: nd.vehicle_type || null });
      setNdMsg(`Added ${d.name} (${d.code}). You can now assign orders to them.`);
      setNd({ name: "", phone: "", preferred_language: "hinglish", vehicle_number: "", vehicle_type: "" });
      drivers.reload();
    } catch (e) { setNdMsg(errorMessage(e)); }
  };

  const addShop = async () => {
    if (ns.name.trim().length < 2) { setNsMsg("Enter the shop name."); return; }
    try {
      const c = await post<Customer>("/api/v1/customers", { ...ns, owner: ns.owner || null, phone: ns.phone || null });
      setNsMsg(`Added ${c.name}. Drivers can say: ${c.aliases.slice(0, 3).join(", ")}.`);
      setNs({ name: "", owner: "", city: "Indore", phone: "", credit_limit_rupees: 50000 });
      setCustomerId(c.id); customers.reload();
    } catch (e) { setNsMsg(errorMessage(e)); }
  };
  const addProduct = async () => {
    if (np.name.trim().length < 2 || !(np.price_rupees > 0)) { setNpMsg("Enter a product name and a price."); return; }
    try {
      const pr = await post<Product>("/api/v1/products", np);
      setNpMsg(`Added ${pr.name} (${pr.sku}) at ${formatInr(pr.unit_price_paise)} per ${pr.unit}.`);
      setNp({ name: "", unit: "carton", price_rupees: 500 });
      setSku(pr.sku); products.reload();
    } catch (e) { setNpMsg(errorMessage(e)); }
  };

  return (
    <>
      <PageHeader title="Orders, shops and delivery partners" subtitle="Added to the end of the driver's route for today – it shows on the driver's phone within a few seconds" />
      <Card title="Order details">
        <div className="form-grid">
          <Field label="Shop">
            <select value={cId} onChange={(e) => setCustomerId(e.target.value)} aria-label="Shop">
              {customers.result.data.map((c) => (
                <option key={c.id} value={c.id}>{c.name}{c.aliases[0] && c.aliases[0] !== c.name ? ` (${c.aliases[0]})` : ""}</option>
              ))}
            </select>
          </Field>
          <Field label="Driver">
            <select value={dId} onChange={(e) => setDriverId(e.target.value)} aria-label="Driver">
              {drivers.result.data.map((d) => <option key={d.id} value={d.id}>{d.name} · {d.code} · {d.vehicle_number}</option>)}
            </select>
          </Field>
          <Field label="Product">
            <select value={sk} onChange={(e) => setSku(e.target.value)} aria-label="Product">
              {products.result.data.map((p) => <option key={p.sku} value={p.sku}>{p.name} – {formatInr(p.unit_price_paise)} per {p.unit}</option>)}
            </select>
          </Field>
          <Field label={`Quantity (${product?.unit ?? "units"})`}>
            <input type="number" min={1} max={10000} value={qty} onChange={(e) => setQty(Number(e.target.value))} aria-label="Quantity" />
          </Field>
        </div>
        <div className="order-total">
          <span>Invoice amount</span>
          <strong>{product ? formatInr(product.unit_price_paise * (qty > 0 ? qty : 0)) : "–"}</strong>
          {customer && <span className="muted">Outstanding {formatInr(customer.outstanding_paise)} of {formatInr(customer.credit_limit_paise)} credit limit</span>}
        </div>
        {error && <div className="error-inline" role="alert">{error}</div>}
        <button className="btn btn-primary" onClick={submit} disabled={saving}>{saving ? "Adding…" : "Add order to route"}</button>
      </Card>
      {created.length > 0 && (
        <Card title="Added just now">
          {created.map((o) => (
            <div key={o.id} className="created-row">
              <Pill tone="success">{o.code}</Pill>
              <span><strong>{o.customer_name}</strong> · {o.ordered_qty} units · {formatInr(o.invoice_paise)} · stop {o.stop_seq}</span>
              <span className="muted">Live on the driver's phone. The driver can say “{o.customer_name} ka order…”.</span>
            </div>
          ))}
          <p className="muted">Follow it on the <Link to="/timeline">live timeline</Link>.</p>
        </Card>
      )}
      <Card title="Today's orders – assign or reassign the delivery partner">
        {listError && <div className="error-inline" role="alert">{listError}</div>}
        {orders.result.state === "loading" ? <Loading /> : orders.result.state === "error" ? <ErrorBox message={orders.result.message} onRetry={orders.reload} /> : (
          <table className="table">
            <thead><tr><th>Order</th><th>Shop</th><th>Goods</th><th>Amount</th><th>Status</th><th>Delivery partner</th></tr></thead>
            <tbody>
              {orders.result.data.map((o) => (
                <tr key={o.id}>
                  <td>{o.code}</td><td>{o.customer_name}</td><td>{o.qty} {o.unit}{o.unit === "box" ? "es" : "s"}</td><td>{formatInr(o.invoice_paise)}</td>
                  <td><Pill tone={o.status === "assigned" ? "info" : "success"}>{o.status === "assigned" ? "To deliver" : o.status}</Pill></td>
                  <td>
                    <select value={o.driver_id} disabled={o.status !== "assigned" || busy === o.id} aria-label={`Delivery partner for ${o.code}`}
                            onChange={(e) => reassign(o.id, e.target.value)}>
                      {dl.map((d) => <option key={d.id} value={d.id}>{d.name} ({d.code})</option>)}
                    </select>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      <Card title="Add a delivery partner">
        <div className="form-grid">
          <Field label="Name"><input value={nd.name} onChange={(e) => setNd({ ...nd, name: e.target.value })} aria-label="Partner name" /></Field>
          <Field label="Phone"><input value={nd.phone} onChange={(e) => setNd({ ...nd, phone: e.target.value })} aria-label="Partner phone" placeholder="+91 …" /></Field>
          <Field label="Language">
            <select value={nd.preferred_language} onChange={(e) => setNd({ ...nd, preferred_language: e.target.value })} aria-label="Partner language">
              {LANGS.map(([c, l]) => <option key={c} value={c}>{l}</option>)}
            </select>
          </Field>
          <Field label="Vehicle number"><input value={nd.vehicle_number} onChange={(e) => setNd({ ...nd, vehicle_number: e.target.value })} aria-label="Vehicle number" placeholder="MP 09 …" /></Field>
          <Field label="Vehicle type"><input value={nd.vehicle_type} onChange={(e) => setNd({ ...nd, vehicle_type: e.target.value })} aria-label="Vehicle type" placeholder="Tata Ace" /></Field>
        </div>
        {ndMsg && <p className="muted" role="status">{ndMsg}</p>}
        <button className="btn btn-primary" onClick={addDriver}>Add delivery partner</button>
      </Card>
      <div className="two-col">
        <Card title="Add a shop">
          <div className="form-grid">
            <Field label="Shop name"><input value={ns.name} onChange={(e) => setNs({ ...ns, name: e.target.value })} aria-label="Shop name" placeholder="e.g. Sai Kirana" /></Field>
            <Field label="Owner (as drivers say it)"><input value={ns.owner} onChange={(e) => setNs({ ...ns, owner: e.target.value })} aria-label="Owner name" placeholder="e.g. Pooja" /></Field>
            <Field label="City"><input value={ns.city} onChange={(e) => setNs({ ...ns, city: e.target.value })} aria-label="City" /></Field>
            <Field label="Phone"><input value={ns.phone} onChange={(e) => setNs({ ...ns, phone: e.target.value })} aria-label="Shop phone" placeholder="+91 …" /></Field>
            <Field label="Credit limit (₹)"><input type="number" min={0} value={ns.credit_limit_rupees} onChange={(e) => setNs({ ...ns, credit_limit_rupees: Number(e.target.value) })} aria-label="Credit limit" /></Field>
          </div>
          {nsMsg && <p className="muted" role="status">{nsMsg}</p>}
          <button className="btn btn-primary" onClick={addShop}>Add shop</button>
        </Card>
        <Card title="Add a product">
          <div className="form-grid">
            <Field label="Product name"><input value={np.name} onChange={(e) => setNp({ ...np, name: e.target.value })} aria-label="Product name" placeholder="e.g. Basmati rice 25 kg" /></Field>
            <Field label="Unit">
              <select value={np.unit} onChange={(e) => setNp({ ...np, unit: e.target.value })} aria-label="Unit">
                {["carton", "tin", "box", "bag", "piece", "crate", "bottle", "packet"].map((u) => <option key={u} value={u}>{u}</option>)}
              </select>
            </Field>
            <Field label="Price per unit (₹)"><input type="number" min={1} value={np.price_rupees} onChange={(e) => setNp({ ...np, price_rupees: Number(e.target.value) })} aria-label="Price" /></Field>
          </div>
          {npMsg && <p className="muted" role="status">{npMsg}</p>}
          <button className="btn btn-primary" onClick={addProduct}>Add product</button>
        </Card>
      </div>
    </>
  );
}
