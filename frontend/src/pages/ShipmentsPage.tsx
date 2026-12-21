import { Boxes, FilterX, Plus, X } from "lucide-react";
import { useEffect, useState } from "react";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { DataTable, type Column } from "../components/ui/DataTable";
import { Input, NumberInput, Select, Textarea } from "../components/ui/Input";
import { Drawer } from "../components/ui/Overlay";
import { PageHeader } from "../components/ui/PageHeader";
import { EmptyState } from "../components/ui/States";
import { FilterDate, FilterSelect, SearchInput, Toolbar } from "../components/ui/Toolbar";
import { RecordBulkActions } from "../features/bulk/BulkActions";
import { useSelection } from "../lib/useSelection";
import { useAuth } from "../context/AuthContext";
import { useToast } from "../context/ToastContext";
import { api } from "../lib/api";
import { formatDate, formatNumber, humanize } from "../lib/format";
import { href, navigate, replaceParams } from "../lib/router";
import { useAsync, useDebounced } from "../lib/useAsync";
import type { BolInput, Carrier, Contract, Shipment, ShipmentInput } from "../types";

const PAGE_SIZE = 50;
export const SHIPMENT_STATUSES = ["booked", "in_transit", "delivered", "partially_delivered", "cancelled"];

export function weightTone(shipment: Pick<Shipment, "billed_weight_kg" | "delivered_weight_kg" | "total_weight_kg">) {
  const reference = shipment.delivered_weight_kg || shipment.total_weight_kg || 0;
  if (!shipment.billed_weight_kg) return "neutral" as const;
  if (reference && shipment.billed_weight_kg > reference * 1.02) return "danger" as const;
  if (reference && shipment.billed_weight_kg >= reference * 0.98) return "good" as const;
  return "info" as const;
}

export function ShipmentsPage({ params }: { params: URLSearchParams }) {
  const { can } = useAuth();
  const [q, setQ] = useState(params.get("q") ?? "");
  const [carrier, setCarrier] = useState(params.get("carrier") ?? "");
  const [status, setStatus] = useState(params.get("status") ?? "");
  const [from, setFrom] = useState(params.get("from") ?? "");
  const [to, setTo] = useState(params.get("to") ?? "");
  const [offset, setOffset] = useState(0);
  const [carriers, setCarriers] = useState<Carrier[]>([]);
  const [creating, setCreating] = useState(false);
  const debouncedQ = useDebounced(q);

  useEffect(() => {
    api.carriers({ limit: 500 }).then((page) => setCarriers(page.items)).catch(() => setCarriers([]));
  }, []);
  const filterKey = [debouncedQ, carrier, status, from, to].join("|");
  const filtered = Boolean(debouncedQ || carrier || status || from || to);
  const selection = useSelection(filterKey);
  const canBulk = can("shipments:write") || can("records:delete");
  useEffect(() => {
    setOffset(0);
    replaceParams({ q: debouncedQ || undefined, carrier: carrier || undefined, status: status || undefined, from: from || undefined, to: to || undefined });
  }, [debouncedQ, carrier, status, from, to]);

  const page = useAsync(() => api.shipments({ q: debouncedQ || undefined, carrier_id: carrier || undefined, status: status || undefined, date_from: from || undefined, date_to: to || undefined, limit: PAGE_SIZE, offset }), [filterKey, offset]);

  const columns: Column<Shipment>[] = [
    { key: "id", header: "Shipment", render: (row) => <div><p className="font-semibold">{row.id}</p><p className="text-xs text-slate-500 dark:text-zinc-400">{row.carrier_name}</p></div> },
    { key: "lane", header: "Lane", render: (row) => row.lane },
    { key: "date", header: "Shipped", hideOnMobile: true, render: (row) => formatDate(row.shipment_date) },
    { key: "status", header: "Status", render: (row) => <Badge tone={row.status === "delivered" ? "good" : row.status === "cancelled" ? "neutral" : "info"}>{humanize(row.status)}</Badge> },
    { key: "bols", header: "BOLs", align: "right", hideOnMobile: true, render: (row) => <span className="tabular-nums">{row.bol_count}</span> },
    { key: "weight", header: "Booked / delivered", align: "right", hideOnMobile: true, render: (row) => <span className="tabular-nums">{formatNumber(row.total_weight_kg)} / {formatNumber(row.delivered_weight_kg, " kg")}</span> },
    { key: "billed", header: "Billed", align: "right", render: (row) => <Badge tone={weightTone(row)}>{formatNumber(row.billed_weight_kg, " kg")}</Badge> },
  ];

  return (
    <>
      <PageHeader
        eyebrow="Master data"
        title="Shipments"
        description="Consignments and their bills of lading. The audit uses delivered BOL weight to catch over-billing and repeat billing on the same shipment."
        actions={can("shipments:write") ? <Button icon={<Plus className="h-4 w-4" />} onClick={() => setCreating(true)}>New shipment</Button> : null}
      />
      <Card className="overflow-hidden">
        <Toolbar>
          <SearchInput value={q} onChange={setQ} placeholder="Search shipment ID or lane" className="lg:max-w-sm" />
          <FilterSelect label="Carrier" value={carrier} onChange={setCarrier}>
            <option value="">All carriers</option>
            {carriers.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
          </FilterSelect>
          <FilterSelect label="Status" value={status} onChange={setStatus}>
            <option value="">All statuses</option>
            {SHIPMENT_STATUSES.map((item) => <option key={item} value={item}>{humanize(item)}</option>)}
          </FilterSelect>
          <FilterDate label="Shipped from" value={from} onChange={setFrom} />
          <FilterDate label="To" value={to} onChange={setTo} />
          {filtered ? <Button variant="ghost" size="sm" icon={<FilterX className="h-3.5 w-3.5" />} onClick={() => { setQ(""); setCarrier(""); setStatus(""); setFrom(""); setTo(""); }}>Clear</Button> : null}
        </Toolbar>
        {canBulk ? (
          <RecordBulkActions
            kind="shipments"
            noun="shipments"
            selected={selection.selected}
            onClear={selection.clear}
            onDone={() => void page.reload()}
            statusPermission="shipments:write"
            statuses={[
              { status: "in_transit", label: "In transit", done: "marked in transit" },
              { status: "delivered", label: "Delivered", done: "marked delivered" },
              { status: "cancelled", label: "Mark cancelled", done: "marked cancelled" },
            ]}
          />
        ) : null}
        <DataTable
          rows={page.data?.items ?? []}
          columns={columns}
          loading={page.loading}
          error={page.error}
          onRetry={page.reload}
          getRowId={(row) => row.id}
          rowHref={(row) => href(`shipments/${encodeURIComponent(row.id)}`)}
          selection={canBulk ? { selected: selection.selected, onChange: selection.setSelected } : undefined}
          pagination={page.data ? { total: page.data.total, limit: PAGE_SIZE, offset, onChange: setOffset } : undefined}
          empty={
            <EmptyState
              icon={<Boxes className="h-5 w-5" />}
              title={debouncedQ || carrier || status ? "No shipments match" : "No shipments yet"}
              description="Record each consignment with its BOLs so invoices can be checked against what was actually delivered."
              action={can("shipments:write") && !debouncedQ ? <Button icon={<Plus className="h-4 w-4" />} onClick={() => setCreating(true)}>New shipment</Button> : undefined}
            />
          }
        />
      </Card>
      <ShipmentDrawer
        open={creating}
        carriers={carriers}
        defaultCarrier={carrier}
        onClose={() => setCreating(false)}
        onSaved={(id) => navigate(`shipments/${encodeURIComponent(id)}`)}
      />
    </>
  );
}

type ShipmentDrawerProps = {
  open: boolean;
  shipment?: Shipment | null;
  carriers: Carrier[];
  defaultCarrier?: string;
  onClose: () => void;
  onSaved: (id: string) => void;
};

type BolDraft = { id: string; delivery_date: string; actual_weight_kg: number | null };

/** Create (with initial BOLs) or edit a shipment's header fields. */
export function ShipmentDrawer({ open, shipment, carriers, defaultCarrier = "", onClose, onSaved }: ShipmentDrawerProps) {
  const { showToast } = useToast();
  const isNew = !shipment;
  const [form, setForm] = useState<Omit<ShipmentInput, "total_weight_kg" | "bols"> & { total_weight_kg: number | null }>({ id: "", carrier_id: "", contract_id: "", lane: "", shipment_date: "", status: "delivered", total_weight_kg: null, notes: "" });
  const [bols, setBols] = useState<BolDraft[]>([]);
  const [contracts, setContracts] = useState<Contract[]>([]);
  const [touched, setTouched] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open) return;
    setTouched(false);
    if (shipment) {
      setForm({ carrier_id: shipment.carrier_id, contract_id: shipment.contract_id ?? "", lane: shipment.lane, shipment_date: shipment.shipment_date ?? "", status: shipment.status ?? "booked", total_weight_kg: shipment.total_weight_kg, notes: shipment.notes ?? "" });
      setBols([]);
    } else {
      setForm({ id: "", carrier_id: defaultCarrier, contract_id: "", lane: "", shipment_date: "", status: "delivered", total_weight_kg: null, notes: "" });
      setBols([{ id: "", delivery_date: "", actual_weight_kg: null }]);
    }
  }, [open, shipment, defaultCarrier]);

  useEffect(() => {
    if (!form.carrier_id) {
      setContracts([]);
      return;
    }
    api.contracts({ carrier_id: form.carrier_id, limit: 500 }).then((page) => setContracts(page.items)).catch(() => setContracts([]));
  }, [form.carrier_id]);

  const contract = contracts.find((item) => item.id === form.contract_id);
  const laneOptions = contract ? contract.rate_card.map((row) => row.lane) : [];
  const errors = {
    carrier_id: !form.carrier_id ? "Choose a carrier." : null,
    lane: !/^[A-Z]{3}-[A-Z]{3}/.test(form.lane.toUpperCase()) ? "Lane like DEL-BOM." : null,
    shipment_date: !form.shipment_date ? "Required." : null,
    total_weight_kg: !form.total_weight_kg || form.total_weight_kg <= 0 ? "Booked weight must be above zero." : null,
    bols: bols.some((bol) => (bol.delivery_date || bol.actual_weight_kg) && (!bol.delivery_date || !bol.actual_weight_kg || bol.actual_weight_kg <= 0)) ? "Each BOL needs a delivery date and weight." : null,
  };
  const invalid = Object.values(errors).some(Boolean);

  async function save() {
    setTouched(true);
    if (invalid) return;
    setBusy(true);
    const payload: ShipmentInput = {
      carrier_id: form.carrier_id,
      contract_id: form.contract_id || null,
      lane: form.lane.trim().toUpperCase(),
      shipment_date: form.shipment_date,
      status: form.status,
      total_weight_kg: form.total_weight_kg!,
      notes: form.notes?.trim() || null,
    };
    try {
      let id: string;
      if (isNew) {
        const filled: BolInput[] = bols
          .filter((bol) => bol.delivery_date && bol.actual_weight_kg)
          .map((bol) => ({ ...(bol.id.trim() ? { id: bol.id.trim().toUpperCase() } : {}), delivery_date: bol.delivery_date, actual_weight_kg: bol.actual_weight_kg! }));
        const created = await api.createShipment({ ...payload, ...(form.id?.trim() ? { id: form.id.trim().toUpperCase() } : {}), bols: filled });
        id = created.id;
      } else {
        const { carrier_id: _carrier, ...patch } = payload;
        await api.updateShipment(shipment!.id, patch);
        id = shipment!.id;
      }
      showToast(isNew ? `Shipment ${id} created.` : `Shipment ${id} updated.`, "success");
      onSaved(id);
      onClose();
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Could not save the shipment.", "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Drawer
      open={open}
      onClose={onClose}
      width="lg"
      eyebrow="Master data"
      title={isNew ? "New shipment" : `Edit ${shipment?.id}`}
      description="Link the shipment to its contract so the audit knows which rate card applies."
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button onClick={save} loading={busy}>{isNew ? "Create shipment" : "Save changes"}</Button></>}
    >
      <div className="grid gap-5">
        <div className="grid gap-4 sm:grid-cols-2">
          <Select label="Carrier" required value={form.carrier_id} disabled={!isNew} onChange={(event) => setForm({ ...form, carrier_id: event.target.value, contract_id: "" })} error={touched ? errors.carrier_id : null}>
            <option value="">Choose a carrier…</option>
            {carriers.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
          </Select>
          {isNew ? <Input label="Shipment ID" value={form.id ?? ""} onChange={(event) => setForm({ ...form, id: event.target.value.toUpperCase() })} hint="Your consignment number. Leave blank to generate." /> : null}
          <Select label="Contract" value={form.contract_id ?? ""} onChange={(event) => setForm({ ...form, contract_id: event.target.value })} disabled={!form.carrier_id} hint={form.carrier_id && !contracts.length ? "This carrier has no contracts yet." : undefined}>
            <option value="">No contract linked</option>
            {contracts.map((item) => <option key={item.id} value={item.id}>{item.id} · {formatDate(item.effective_date)} – {formatDate(item.expiry_date)}</option>)}
          </Select>
          <Input label="Lane" required list="shipment-lane-options" value={form.lane} onChange={(event) => setForm({ ...form, lane: event.target.value.toUpperCase() })} error={touched ? errors.lane : null} placeholder="DEL-BOM" />
          <datalist id="shipment-lane-options">{laneOptions.map((lane) => <option key={lane} value={lane} />)}</datalist>
          <Input label="Shipment date" type="date" required value={form.shipment_date} onChange={(event) => setForm({ ...form, shipment_date: event.target.value })} error={touched ? errors.shipment_date : null} className="dark:[color-scheme:dark]" />
          <Select label="Status" value={form.status ?? "booked"} onChange={(event) => setForm({ ...form, status: event.target.value })}>
            {SHIPMENT_STATUSES.map((item) => <option key={item} value={item}>{humanize(item)}</option>)}
          </Select>
          <NumberInput label="Booked weight (kg)" required min="0" value={form.total_weight_kg} onValueChange={(value) => setForm({ ...form, total_weight_kg: value })} error={touched ? errors.total_weight_kg : null} />
          <Textarea label="Notes" rows={2} value={form.notes ?? ""} onChange={(event) => setForm({ ...form, notes: event.target.value })} wrapperClassName="sm:col-span-2" />
        </div>

        {isNew ? (
          <div>
            <div className="mb-3 flex items-center justify-between">
              <div>
                <h3 className="text-sm font-semibold">Bills of lading</h3>
                <p className={`text-xs ${touched && errors.bols ? "text-rose-600 dark:text-rose-300" : "text-slate-500 dark:text-zinc-400"}`}>{touched && errors.bols ? errors.bols : "Delivered weights. You can add more later."}</p>
              </div>
              <Button size="sm" variant="secondary" icon={<Plus className="h-3.5 w-3.5" />} onClick={() => setBols([...bols, { id: "", delivery_date: "", actual_weight_kg: null }])}>Add BOL</Button>
            </div>
            <div className="grid gap-3">
              {bols.map((bol, index) => (
                <div key={index} className="grid items-end gap-3 rounded-xl border border-slate-200 p-3 dark:border-white/10 sm:grid-cols-[1fr_1fr_1fr_auto]">
                  <Input label="BOL number" value={bol.id} onChange={(event) => setBols(bols.map((item, i) => (i === index ? { ...item, id: event.target.value } : item)))} hint="Optional" />
                  <Input label="Delivered on" type="date" value={bol.delivery_date} onChange={(event) => setBols(bols.map((item, i) => (i === index ? { ...item, delivery_date: event.target.value } : item)))} className="dark:[color-scheme:dark]" />
                  <NumberInput label="Weight (kg)" min="0" value={bol.actual_weight_kg} onValueChange={(value) => setBols(bols.map((item, i) => (i === index ? { ...item, actual_weight_kg: value } : item)))} />
                  <Button size="icon" variant="ghost" aria-label="Remove BOL" onClick={() => setBols(bols.filter((_, i) => i !== index))}><X className="h-4 w-4" /></Button>
                </div>
              ))}
            </div>
          </div>
        ) : null}
      </div>
    </Drawer>
  );
}
