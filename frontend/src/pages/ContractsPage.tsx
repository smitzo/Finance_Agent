import { Copy, FileText, FilterX, Pencil, Plus, Trash2, X } from "lucide-react";
import { useEffect, useState } from "react";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { DataTable, type Column } from "../components/ui/DataTable";
import { Input, NumberInput, Select, Textarea } from "../components/ui/Input";
import { ConfirmDialog, Drawer } from "../components/ui/Overlay";
import { PageHeader } from "../components/ui/PageHeader";
import { EmptyState } from "../components/ui/States";
import { FilterDate, FilterSelect, SearchInput, Toolbar } from "../components/ui/Toolbar";
import { RecordBulkActions } from "../features/bulk/BulkActions";
import { useSelection } from "../lib/useSelection";
import { useAuth } from "../context/AuthContext";
import { useToast } from "../context/ToastContext";
import { api } from "../lib/api";
import { formatCurrency, formatDate } from "../lib/format";
import { replaceParams } from "../lib/router";
import { useAsync, useDebounced } from "../lib/useAsync";
import type { Carrier, Contract, ContractInput, RateRow } from "../types";

const PAGE_SIZE = 50;

function emptyRow(): RateRow {
  return { lane: "", unit: "kg", rate_per_kg: null, min_charge: null, fuel_surcharge_percent: 0, gst_percent: null };
}

function rateSummary(row: RateRow) {
  if (row.unit === "FTL") return `${formatCurrency(row.rate_per_unit)}/truck`;
  return `${formatCurrency(row.rate_per_kg, true)}/kg`;
}

function contractState(contract: Contract): { label: string; tone: "good" | "warn" | "neutral" | "info" } {
  if (contract.status !== "active") {
    const label = contract.status.charAt(0).toUpperCase() + contract.status.slice(1).replace(/_/g, " ");
    return { label, tone: "neutral" };
  }
  if (contract.is_active_today) return { label: "In force", tone: "good" };
  const today = new Date().toISOString().slice(0, 10);
  if (contract.effective_date > today) return { label: "Upcoming", tone: "info" };
  return { label: "Expired", tone: "warn" };
}

export function ContractsPage({ params }: { params: URLSearchParams }) {
  const { can } = useAuth();
  const { showToast } = useToast();
  const [q, setQ] = useState(params.get("q") ?? "");
  const [carrier, setCarrier] = useState(params.get("carrier") ?? "");
  const [status, setStatus] = useState(params.get("status") ?? "");
  const [from, setFrom] = useState(params.get("from") ?? "");
  const [to, setTo] = useState(params.get("to") ?? "");
  const [offset, setOffset] = useState(0);
  const [carriers, setCarriers] = useState<Carrier[]>([]);
  const [editing, setEditing] = useState<Contract | "new" | null>(null);
  const [copyFrom, setCopyFrom] = useState<Contract | null>(null);
  const [deleting, setDeleting] = useState<Contract | null>(null);
  const [busy, setBusy] = useState(false);
  const debouncedQ = useDebounced(q);

  useEffect(() => {
    api.carriers({ limit: 500 }).then((page) => setCarriers(page.items)).catch(() => setCarriers([]));
  }, []);
  const filterKey = [debouncedQ, carrier, status, from, to].join("|");
  const filtered = Boolean(debouncedQ || carrier || status || from || to);
  const selection = useSelection(filterKey);
  const canBulk = can("records:write") || can("records:delete");
  useEffect(() => {
    setOffset(0);
    replaceParams({ q: debouncedQ || undefined, carrier: carrier || undefined, status: status || undefined, from: from || undefined, to: to || undefined });
  }, [debouncedQ, carrier, status, from, to]);

  const page = useAsync(() => api.contracts({ q: debouncedQ || undefined, carrier_id: carrier || undefined, status: status || undefined, date_from: from || undefined, date_to: to || undefined, limit: PAGE_SIZE, offset }), [filterKey, offset]);

  async function remove() {
    if (!deleting) return;
    setBusy(true);
    try {
      await api.deleteContract(deleting.id);
      showToast(`Contract ${deleting.id} deleted.`, "success");
      void page.reload();
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Could not delete the contract.", "error");
    } finally {
      setBusy(false);
      setDeleting(null);
    }
  }

  const columns: Column<Contract>[] = [
    { key: "id", header: "Contract", render: (row) => <div><p className="font-semibold">{row.id}</p><p className="text-xs text-slate-500 dark:text-zinc-400">{row.carrier_name}</p></div> },
    { key: "period", header: "Valid", render: (row) => <span className="whitespace-nowrap text-sm">{formatDate(row.effective_date)} – {formatDate(row.expiry_date)}</span> },
    {
      key: "lanes",
      header: "Lanes",
      hideOnMobile: true,
      className: "max-w-[320px]",
      render: (row) => (
        <div className="flex flex-wrap gap-1">
          {row.rate_card.slice(0, 4).map((rate, index) => <Badge key={`${rate.lane}-${index}`} tone="neutral">{rate.lane} · {rateSummary(rate)}</Badge>)}
          {row.rate_card.length > 4 ? <Badge>+{row.rate_card.length - 4}</Badge> : null}
        </div>
      ),
    },
    { key: "status", header: "Status", render: (row) => { const state = contractState(row); return <Badge tone={state.tone}>{state.label}</Badge>; } },
    {
      key: "actions",
      header: "",
      align: "right",
      render: (row) => (
        <div className="flex justify-end gap-1">
          {can("records:write") ? (
            <>
              <Button size="icon" variant="ghost" aria-label={`Renew ${row.id} as a new contract`} title="Copy as new contract" onClick={(event) => { event.stopPropagation(); setCopyFrom(row); setEditing("new"); }}><Copy className="h-4 w-4" /></Button>
              <Button size="icon" variant="ghost" aria-label={`Edit ${row.id}`} onClick={(event) => { event.stopPropagation(); setEditing(row); }}><Pencil className="h-4 w-4" /></Button>
            </>
          ) : null}
          {can("records:delete") ? <Button size="icon" variant="ghost" aria-label={`Delete ${row.id}`} onClick={(event) => { event.stopPropagation(); setDeleting(row); }}><Trash2 className="h-4 w-4 text-rose-600" /></Button> : null}
        </div>
      ),
    },
  ];

  return (
    <>
      <PageHeader
        eyebrow="Master data"
        title="Contracts"
        description="Rate cards the audit checks every invoice against: lane rates, minimum charges, fuel surcharge revisions and GST."
        actions={can("records:write") ? <Button icon={<Plus className="h-4 w-4" />} onClick={() => { setCopyFrom(null); setEditing("new"); }}>New contract</Button> : null}
      />
      <Card className="overflow-hidden">
        <Toolbar>
          <SearchInput value={q} onChange={setQ} placeholder="Search contract ID, lane or notes" className="lg:max-w-sm" />
          <FilterSelect label="Carrier" value={carrier} onChange={setCarrier}>
            <option value="">All carriers</option>
            {carriers.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
          </FilterSelect>
          <FilterSelect label="Status" value={status} onChange={setStatus}>
            <option value="">All statuses</option>
            {["active", "draft", "suspended", "expired", "inactive"].map((item) => <option key={item} value={item}>{item[0].toUpperCase() + item.slice(1)}</option>)}
          </FilterSelect>
          <FilterDate label="In force from" value={from} onChange={setFrom} />
          <FilterDate label="To" value={to} onChange={setTo} />
          {filtered ? <Button variant="ghost" size="sm" icon={<FilterX className="h-3.5 w-3.5" />} onClick={() => { setQ(""); setCarrier(""); setStatus(""); setFrom(""); setTo(""); }}>Clear</Button> : null}
        </Toolbar>
        {canBulk ? (
          <RecordBulkActions
            kind="contracts"
            noun="contracts"
            selected={selection.selected}
            onClear={selection.clear}
            onDone={() => void page.reload()}
            statuses={[
              { status: "active", label: "Activate", done: "activated" },
              { status: "suspended", label: "Suspend", done: "suspended" },
              { status: "expired", label: "Mark expired", done: "marked expired" },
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
          onRowClick={(row) => setEditing(row)}
          selection={canBulk ? { selected: selection.selected, onChange: selection.setSelected } : undefined}
          pagination={page.data ? { total: page.data.total, limit: PAGE_SIZE, offset, onChange: setOffset } : undefined}
          empty={
            <EmptyState
              icon={<FileText className="h-5 w-5" />}
              title={debouncedQ || carrier ? "No contracts match" : "No contracts yet"}
              description="Without a contract the audit cannot verify rates, so every invoice is held for review."
              action={can("records:write") && carriers.length ? <Button icon={<Plus className="h-4 w-4" />} onClick={() => setEditing("new")}>New contract</Button> : undefined}
            />
          }
        />
      </Card>
      <ContractDrawer
        contract={editing}
        copyFrom={copyFrom}
        carriers={carriers}
        defaultCarrier={carrier}
        readOnly={!can("records:write")}
        onClose={() => { setEditing(null); setCopyFrom(null); }}
        onSaved={() => void page.reload()}
      />
      <ConfirmDialog
        open={Boolean(deleting)}
        title="Delete this contract?"
        subject={deleting ? `${deleting.id} · ${deleting.carrier_name}` : ""}
        description="Contracts referenced by shipments cannot be deleted. Mark it inactive instead to keep the audit history intact."
        busy={busy}
        onConfirm={remove}
        onCancel={() => setDeleting(null)}
      />
    </>
  );
}

type DrawerProps = {
  contract: Contract | "new" | null;
  copyFrom: Contract | null;
  carriers: Carrier[];
  defaultCarrier: string;
  readOnly: boolean;
  onClose: () => void;
  onSaved: () => void;
};

function ContractDrawer({ contract, copyFrom, carriers, defaultCarrier, readOnly, onClose, onSaved }: DrawerProps) {
  const { showToast } = useToast();
  const [form, setForm] = useState<ContractInput>({ carrier_id: "", effective_date: "", expiry_date: "", status: "active", notes: "", rate_card: [emptyRow()] });
  const [touched, setTouched] = useState(false);
  const [busy, setBusy] = useState(false);
  const isNew = contract === "new";

  useEffect(() => {
    setTouched(false);
    if (contract === "new") {
      const source = copyFrom;
      setForm({
        id: "",
        carrier_id: source?.carrier_id ?? defaultCarrier ?? "",
        effective_date: source ? source.expiry_date : "",
        expiry_date: "",
        status: "active",
        notes: source ? `Renewal of ${source.id}` : "",
        rate_card: source ? source.rate_card.map((row) => ({ ...row })) : [emptyRow()],
      });
    } else if (contract) {
      setForm({ carrier_id: contract.carrier_id, effective_date: contract.effective_date, expiry_date: contract.expiry_date, status: contract.status, notes: contract.notes ?? "", rate_card: contract.rate_card.map((row) => ({ ...row })) });
    }
  }, [contract, copyFrom, defaultCarrier]);

  const setRow = (index: number, patch: Partial<RateRow>) =>
    setForm((current) => ({ ...current, rate_card: current.rate_card.map((row, rowIndex) => (rowIndex === index ? { ...row, ...patch } : row)) }));

  const rowErrors = form.rate_card.map((row) => {
    const errors: string[] = [];
    if (!/^[A-Z]{3}-[A-Z]{3}/.test(row.lane.toUpperCase())) errors.push("Lane like DEL-BOM");
    if (row.unit === "FTL") {
      if (!row.rate_per_unit || row.rate_per_unit <= 0) errors.push("Truck rate");
      if (!row.unit_capacity_kg || row.unit_capacity_kg <= 0) errors.push("Truck capacity");
    } else if (!row.rate_per_kg || row.rate_per_kg <= 0) errors.push("Rate per kg");
    if (row.fuel_surcharge_percent < 0 || row.fuel_surcharge_percent > 100) errors.push("Fuel 0–100%");
    if (row.revised_on && row.revised_fuel_surcharge_percent == null) errors.push("Revised fuel %");
    return errors;
  });
  const lanes = form.rate_card.map((row) => row.lane.toUpperCase());
  const duplicateLane = lanes.find((lane, index) => lane && lanes.indexOf(lane) !== index);
  const errors = {
    carrier_id: !form.carrier_id ? "Choose a carrier." : null,
    effective_date: !form.effective_date ? "Required." : null,
    expiry_date: !form.expiry_date ? "Required." : form.effective_date && form.expiry_date < form.effective_date ? "Must be after the start date." : null,
    rate_card: !form.rate_card.length ? "Add at least one lane." : duplicateLane ? `Lane ${duplicateLane} appears twice.` : rowErrors.some((items) => items.length) ? "Complete the highlighted lanes." : null,
  };
  const invalid = Object.values(errors).some(Boolean);

  async function save() {
    setTouched(true);
    if (invalid || !contract) return;
    setBusy(true);
    const payload: ContractInput = {
      ...form,
      id: isNew && form.id?.trim() ? form.id.trim().toUpperCase() : undefined,
      notes: form.notes?.trim() || null,
      rate_card: form.rate_card.map((row) => {
        const base: RateRow = {
          lane: row.lane.trim().toUpperCase(),
          description: row.description?.trim() || null,
          unit: row.unit === "FTL" ? "FTL" : "kg",
          min_charge: row.min_charge ?? null,
          fuel_surcharge_percent: row.fuel_surcharge_percent,
          revised_on: row.revised_on || null,
          revised_fuel_surcharge_percent: row.revised_on ? row.revised_fuel_surcharge_percent ?? null : null,
          gst_percent: row.gst_percent ?? null,
        };
        return row.unit === "FTL"
          ? { ...base, rate_per_unit: row.rate_per_unit, unit_capacity_kg: row.unit_capacity_kg, alternate_rate_per_kg: row.alternate_rate_per_kg ?? null }
          : { ...base, rate_per_kg: row.rate_per_kg, min_weight_kg: row.min_weight_kg ?? null };
      }),
    };
    if (!isNew) delete payload.id;
    try {
      if (contract === "new") await api.createContract(payload);
      else {
        const { id: _id, carrier_id: _carrier, ...patch } = payload;
        await api.updateContract(contract.id, patch);
      }
      showToast(isNew ? "Contract created." : "Contract updated. Re-audit open invoices to apply new rates.", "success");
      onSaved();
      onClose();
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Could not save the contract.", "error");
    } finally {
      setBusy(false);
    }
  }

  const title = isNew ? (copyFrom ? `Renew ${copyFrom.id}` : "New contract") : readOnly ? `Contract ${typeof contract === "object" && contract ? contract.id : ""}` : `Edit ${typeof contract === "object" && contract ? contract.id : ""}`;

  return (
    <Drawer
      open={Boolean(contract)}
      onClose={onClose}
      width="xl"
      eyebrow="Master data"
      title={title}
      description="Each lane row defines how the audit computes the expected charge for invoices on that lane."
      footer={readOnly ? <Button variant="secondary" onClick={onClose}>Close</Button> : <><Button variant="secondary" onClick={onClose}>Cancel</Button><Button onClick={save} loading={busy}>{isNew ? "Create contract" : "Save changes"}</Button></>}
    >
      <fieldset disabled={readOnly} className="grid gap-5">
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Select label="Carrier" required value={form.carrier_id} onChange={(event) => setForm({ ...form, carrier_id: event.target.value })} disabled={!isNew || readOnly} error={touched ? errors.carrier_id : null} wrapperClassName="lg:col-span-2">
            <option value="">Choose a carrier…</option>
            {carriers.map((item) => <option key={item.id} value={item.id}>{item.name} ({item.carrier_code})</option>)}
          </Select>
          {isNew ? <Input label="Contract ID" value={form.id ?? ""} onChange={(event) => setForm({ ...form, id: event.target.value.toUpperCase() })} hint="Leave blank to generate." /> : null}
          <Select label="Status" value={form.status} onChange={(event) => setForm({ ...form, status: event.target.value })}>
            <option value="active">Active</option>
            <option value="inactive">Inactive</option>
            <option value="expired">Expired</option>
          </Select>
          <Input label="Effective from" type="date" required value={form.effective_date} onChange={(event) => setForm({ ...form, effective_date: event.target.value })} error={touched ? errors.effective_date : null} className="dark:[color-scheme:dark]" />
          <Input label="Expires on" type="date" required value={form.expiry_date} onChange={(event) => setForm({ ...form, expiry_date: event.target.value })} error={touched ? errors.expiry_date : null} className="dark:[color-scheme:dark]" />
          <Textarea label="Notes" value={form.notes ?? ""} onChange={(event) => setForm({ ...form, notes: event.target.value })} wrapperClassName="sm:col-span-2" rows={2} />
        </div>

        <div>
          <div className="mb-3 flex items-center justify-between">
            <div>
              <h3 className="text-sm font-semibold">Rate card</h3>
              {touched && errors.rate_card ? <p className="text-xs text-rose-600 dark:text-rose-300">{errors.rate_card}</p> : <p className="text-xs text-slate-500 dark:text-zinc-400">One row per lane.</p>}
            </div>
            {!readOnly ? <Button size="sm" variant="secondary" icon={<Plus className="h-3.5 w-3.5" />} onClick={() => setForm({ ...form, rate_card: [...form.rate_card, emptyRow()] })}>Add lane</Button> : null}
          </div>
          <div className="grid gap-3">
            {form.rate_card.map((row, index) => (
              <div key={index} className={`rounded-xl border p-4 ${touched && rowErrors[index].length ? "border-rose-300 dark:border-rose-400/40" : "border-slate-200 dark:border-white/10"}`}>
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                  <Input label="Lane" required value={row.lane} onChange={(event) => setRow(index, { lane: event.target.value.toUpperCase() })} placeholder="DEL-BOM" />
                  <Select label="Billing unit" value={row.unit ?? "kg"} onChange={(event) => setRow(index, { unit: event.target.value as "kg" | "FTL" })}>
                    <option value="kg">Per kg</option>
                    <option value="FTL">Full truckload</option>
                  </Select>
                  {row.unit === "FTL" ? (
                    <>
                      <NumberInput label="Rate per truck (₹)" required min="0" step="0.01" value={row.rate_per_unit} onValueChange={(value) => setRow(index, { rate_per_unit: value })} />
                      <NumberInput label="Truck capacity (kg)" required min="0" value={row.unit_capacity_kg} onValueChange={(value) => setRow(index, { unit_capacity_kg: value })} />
                      <NumberInput label="Alternate rate per kg" min="0" step="0.01" value={row.alternate_rate_per_kg} onValueChange={(value) => setRow(index, { alternate_rate_per_kg: value })} hint="For part loads, optional." />
                    </>
                  ) : (
                    <>
                      <NumberInput label="Rate per kg (₹)" required min="0" step="0.01" value={row.rate_per_kg} onValueChange={(value) => setRow(index, { rate_per_kg: value })} />
                      <NumberInput label="Minimum weight (kg)" min="0" value={row.min_weight_kg} onValueChange={(value) => setRow(index, { min_weight_kg: value })} />
                    </>
                  )}
                  <NumberInput label="Minimum charge (₹)" min="0" step="0.01" value={row.min_charge} onValueChange={(value) => setRow(index, { min_charge: value })} />
                  <NumberInput label="Fuel surcharge %" required min="0" max="100" step="0.1" value={row.fuel_surcharge_percent} onValueChange={(value) => setRow(index, { fuel_surcharge_percent: value ?? 0 })} />
                  <Input label="Fuel revised on" type="date" value={row.revised_on ?? ""} onChange={(event) => setRow(index, { revised_on: event.target.value || null })} className="dark:[color-scheme:dark]" />
                  {row.revised_on ? <NumberInput label="Revised fuel %" required min="0" max="100" step="0.1" value={row.revised_fuel_surcharge_percent} onValueChange={(value) => setRow(index, { revised_fuel_surcharge_percent: value })} /> : null}
                  <Select label="GST" value={row.gst_percent == null ? "" : String(row.gst_percent)} onChange={(event) => setRow(index, { gst_percent: event.target.value === "" ? null : Number(event.target.value) })}>
                    <option value="">Any valid slab</option>
                    <option value="0">0% (exempt)</option>
                    <option value="5">5%</option>
                    <option value="12">12%</option>
                    <option value="18">18%</option>
                  </Select>
                  <Input label="Description" value={row.description ?? ""} onChange={(event) => setRow(index, { description: event.target.value })} wrapperClassName="sm:col-span-2" />
                </div>
                <div className="mt-3 flex items-center justify-between gap-3">
                  <p className="text-xs text-rose-600 dark:text-rose-300">{touched && rowErrors[index].length ? `Missing: ${rowErrors[index].join(", ")}` : ""}</p>
                  {!readOnly && form.rate_card.length > 1 ? (
                    <Button size="sm" variant="ghost" icon={<X className="h-3.5 w-3.5" />} onClick={() => setForm({ ...form, rate_card: form.rate_card.filter((_, rowIndex) => rowIndex !== index) })}>Remove lane</Button>
                  ) : null}
                </div>
              </div>
            ))}
          </div>
        </div>
      </fieldset>
    </Drawer>
  );
}
