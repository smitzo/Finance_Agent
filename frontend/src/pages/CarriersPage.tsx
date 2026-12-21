import { FilterX, Pencil, Plus, Trash2, Truck } from "lucide-react";
import { useEffect, useState } from "react";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { DataTable, type Column } from "../components/ui/DataTable";
import { Input, Select } from "../components/ui/Input";
import { ConfirmDialog, Drawer } from "../components/ui/Overlay";
import { PageHeader } from "../components/ui/PageHeader";
import { EmptyState } from "../components/ui/States";
import { FilterDate, FilterSelect, SearchInput, Toolbar } from "../components/ui/Toolbar";
import { RecordBulkActions } from "../features/bulk/BulkActions";
import { useSelection } from "../lib/useSelection";
import { useAuth } from "../context/AuthContext";
import { useToast } from "../context/ToastContext";
import { api } from "../lib/api";
import { formatDate } from "../lib/format";
import { href } from "../lib/router";
import { useAsync, useDebounced } from "../lib/useAsync";
import type { Carrier, CarrierInput } from "../types";

const PAGE_SIZE = 50;
const GSTIN_PATTERN = /^\d{2}[A-Z]{5}\d{4}[A-Z][A-Z\d]Z[A-Z\d]$/;

export function CarriersPage() {
  const { can } = useAuth();
  const { showToast } = useToast();
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [offset, setOffset] = useState(0);
  const [editing, setEditing] = useState<Carrier | "new" | null>(null);
  const [deleting, setDeleting] = useState<Carrier | null>(null);
  const [busy, setBusy] = useState(false);
  const debouncedQ = useDebounced(q);
  const filterKey = [debouncedQ, status, from, to].join("|");
  useEffect(() => setOffset(0), [filterKey]);
  const filtered = Boolean(debouncedQ || status || from || to);
  const selection = useSelection(filterKey);
  const canBulk = can("records:write") || can("records:delete");

  const page = useAsync(() => api.carriers({ q: debouncedQ || undefined, status: status || undefined, date_from: from || undefined, date_to: to || undefined, limit: PAGE_SIZE, offset }), [filterKey, offset]);

  async function remove() {
    if (!deleting) return;
    setBusy(true);
    try {
      await api.deleteCarrier(deleting.id);
      showToast(`${deleting.name} deleted.`, "success");
      setDeleting(null);
      void page.reload();
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Could not delete the carrier.", "error");
      setDeleting(null);
    } finally {
      setBusy(false);
    }
  }

  const columns: Column<Carrier>[] = [
    {
      key: "name",
      header: "Carrier",
      render: (row) => (
        <div className="flex items-center gap-3">
          <span className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-slate-100 text-xs font-bold text-slate-600 dark:bg-white/10 dark:text-zinc-200">{row.carrier_code.slice(0, 3)}</span>
          <div className="min-w-0"><p className="truncate font-semibold">{row.name}</p><p className="text-xs text-slate-500 dark:text-zinc-400">{row.carrier_code} · {row.id}</p></div>
        </div>
      ),
    },
    { key: "gstin", header: "GSTIN", hideOnMobile: true, render: (row) => <span className="font-mono text-xs">{row.gstin ?? "—"}</span> },
    { key: "contracts", header: "Contracts", align: "right", render: (row) => <a onClick={(event) => event.stopPropagation()} className="tabular-nums text-emerald-700 hover:underline dark:text-accent" href={href("contracts", { carrier: row.id })}>{row.contract_count}</a> },
    { key: "shipments", header: "Shipments", align: "right", hideOnMobile: true, render: (row) => <a onClick={(event) => event.stopPropagation()} className="tabular-nums text-emerald-700 hover:underline dark:text-accent" href={href("shipments", { carrier: row.id })}>{row.shipment_count}</a> },
    { key: "bills", header: "Invoices", align: "right", hideOnMobile: true, render: (row) => <a onClick={(event) => event.stopPropagation()} className="tabular-nums text-emerald-700 hover:underline dark:text-accent" href={href("invoices", { carrier: row.id })}>{row.bill_count}</a> },
    { key: "open", header: "Open exceptions", align: "right", render: (row) => (row.open_exceptions ? <Badge tone="warn">{row.open_exceptions}</Badge> : <span className="text-slate-400">0</span>) },
    { key: "status", header: "Status", render: (row) => <Badge tone={row.status === "active" ? "good" : "neutral"}>{row.status}</Badge> },
    {
      key: "actions",
      header: "",
      align: "right",
      render: (row) => (
        <div className="flex justify-end gap-1">
          {can("records:write") ? <Button size="icon" variant="ghost" aria-label={`Edit ${row.name}`} onClick={(event) => { event.stopPropagation(); setEditing(row); }}><Pencil className="h-4 w-4" /></Button> : null}
          {can("records:delete") ? <Button size="icon" variant="ghost" aria-label={`Delete ${row.name}`} onClick={(event) => { event.stopPropagation(); setDeleting(row); }}><Trash2 className="h-4 w-4 text-rose-600" /></Button> : null}
        </div>
      ),
    },
  ];

  return (
    <>
      <PageHeader
        eyebrow="Master data"
        title="Carriers"
        description="Transporters that invoice you. The audit matches invoices to these records by carrier ID, or by name when the ID is missing."
        actions={can("records:write") ? <Button icon={<Plus className="h-4 w-4" />} onClick={() => setEditing("new")}>Add carrier</Button> : null}
      />
      <Card className="overflow-hidden">
        <Toolbar>
          <SearchInput value={q} onChange={setQ} placeholder="Search name, code or GSTIN" className="lg:max-w-sm" />
          <FilterSelect label="Status" value={status} onChange={setStatus}>
            <option value="">All</option>
            <option value="active">Active</option>
            <option value="inactive">Inactive</option>
          </FilterSelect>
          <FilterDate label="Onboarded from" value={from} onChange={setFrom} />
          <FilterDate label="To" value={to} onChange={setTo} />
          {filtered ? <Button variant="ghost" size="sm" icon={<FilterX className="h-3.5 w-3.5" />} onClick={() => { setQ(""); setStatus(""); setFrom(""); setTo(""); }}>Clear</Button> : null}
        </Toolbar>
        {canBulk ? (
          <RecordBulkActions
            kind="carriers"
            noun="carriers"
            selected={selection.selected}
            onClear={selection.clear}
            onDone={() => void page.reload()}
            statuses={[{ status: "active", label: "Activate", done: "activated" }, { status: "inactive", label: "Deactivate", done: "deactivated" }]}
          />
        ) : null}
        <DataTable
          rows={page.data?.items ?? []}
          columns={columns}
          loading={page.loading}
          error={page.error}
          onRetry={page.reload}
          getRowId={(row) => row.id}
          onRowClick={can("records:write") ? (row) => setEditing(row) : undefined}
          selection={canBulk ? { selected: selection.selected, onChange: selection.setSelected } : undefined}
          pagination={page.data ? { total: page.data.total, limit: PAGE_SIZE, offset, onChange: setOffset } : undefined}
          empty={
            <EmptyState
              icon={<Truck className="h-5 w-5" />}
              title={debouncedQ || status ? "No carriers match" : "No carriers yet"}
              description="Add each transporter with its carrier code and GSTIN before recording contracts and shipments."
              action={can("records:write") && !debouncedQ ? <Button icon={<Plus className="h-4 w-4" />} onClick={() => setEditing("new")}>Add carrier</Button> : undefined}
            />
          }
        />
      </Card>
      <CarrierDrawer carrier={editing} onClose={() => setEditing(null)} onSaved={() => void page.reload()} />
      <ConfirmDialog
        open={Boolean(deleting)}
        title="Delete this carrier?"
        subject={deleting ? `${deleting.name} (${deleting.carrier_code})` : ""}
        description="Carriers with contracts or shipments cannot be deleted — remove those first, or mark the carrier inactive instead."
        busy={busy}
        onConfirm={remove}
        onCancel={() => setDeleting(null)}
      />
    </>
  );
}

function CarrierDrawer({ carrier, onClose, onSaved }: { carrier: Carrier | "new" | null; onClose: () => void; onSaved: () => void }) {
  const { showToast } = useToast();
  const [form, setForm] = useState<CarrierInput>({ name: "", carrier_code: "", gstin: "", bank_account: "", status: "active", onboarded_on: "" });
  const [touched, setTouched] = useState(false);
  const [busy, setBusy] = useState(false);
  const isNew = carrier === "new";

  useEffect(() => {
    setTouched(false);
    if (carrier === "new") setForm({ name: "", carrier_code: "", gstin: "", bank_account: "", status: "active", onboarded_on: "" });
    else if (carrier) setForm({ name: carrier.name, carrier_code: carrier.carrier_code, gstin: carrier.gstin ?? "", bank_account: carrier.bank_account ?? "", status: carrier.status, onboarded_on: carrier.onboarded_on ?? "" });
  }, [carrier]);

  const set = (key: keyof CarrierInput, value: string) => setForm((current) => ({ ...current, [key]: value }));
  const errors = {
    name: form.name.trim().length < 2 ? "Enter the carrier's legal or trade name." : null,
    carrier_code: !/^[A-Za-z0-9]{2,10}$/.test(form.carrier_code) ? "2–10 letters or digits, e.g. KRW." : null,
    gstin: form.gstin && !GSTIN_PATTERN.test(form.gstin.toUpperCase()) ? "15-character GSTIN, e.g. 27AAACK1234Q1Z5." : null,
  };
  const invalid = Object.values(errors).some(Boolean);

  async function save() {
    setTouched(true);
    if (invalid || !carrier) return;
    setBusy(true);
    const payload: CarrierInput = {
      name: form.name.trim(),
      carrier_code: form.carrier_code.trim().toUpperCase(),
      gstin: form.gstin?.trim().toUpperCase() || null,
      bank_account: form.bank_account?.trim() || null,
      status: form.status,
      onboarded_on: form.onboarded_on || null,
    };
    try {
      if (carrier === "new") await api.createCarrier(payload);
      else await api.updateCarrier(carrier.id, payload);
      showToast(`${payload.name} ${isNew ? "added" : "updated"}.`, "success");
      onSaved();
      onClose();
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Could not save the carrier.", "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Drawer
      open={Boolean(carrier)}
      onClose={onClose}
      width="md"
      eyebrow="Master data"
      title={isNew ? "Add carrier" : `Edit ${typeof carrier === "object" && carrier ? carrier.name : ""}`}
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button onClick={save} loading={busy}>{isNew ? "Add carrier" : "Save changes"}</Button></>}
    >
      <form className="grid gap-4" onSubmit={(event) => { event.preventDefault(); void save(); }}>
        <Input label="Carrier name" required value={form.name} onChange={(event) => set("name", event.target.value)} error={touched ? errors.name : null} />
        <div className="grid gap-4 sm:grid-cols-2">
          <Input label="Carrier code" required value={form.carrier_code} onChange={(event) => set("carrier_code", event.target.value.toUpperCase())} error={touched ? errors.carrier_code : null} hint="Short code used on invoices." />
          <Select label="Status" value={form.status} onChange={(event) => set("status", event.target.value)}>
            <option value="active">Active</option>
            <option value="inactive">Inactive</option>
          </Select>
        </div>
        <Input label="GSTIN" value={form.gstin ?? ""} onChange={(event) => set("gstin", event.target.value.toUpperCase())} error={touched ? errors.gstin : null} />
        <Input label="Bank account" value={form.bank_account ?? ""} onChange={(event) => set("bank_account", event.target.value)} hint="For payment-file reconciliation." />
        <Input label="Onboarded on" type="date" value={form.onboarded_on ?? ""} onChange={(event) => set("onboarded_on", event.target.value)} hint={typeof carrier === "object" && carrier?.onboarded_on ? `Currently ${formatDate(carrier.onboarded_on)}` : undefined} className="dark:[color-scheme:dark]" />
        <button type="submit" className="hidden" />
      </form>
    </Drawer>
  );
}
