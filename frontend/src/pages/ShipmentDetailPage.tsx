import { FileInput, Pencil, Plus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { Badge } from "../components/ui/Badge";
import { Button, LinkButton } from "../components/ui/Button";
import { Card, CardBody, CardHeader } from "../components/ui/Card";
import { DataTable } from "../components/ui/DataTable";
import { DescriptionList } from "../components/ui/DescriptionList";
import { Input, NumberInput, Textarea } from "../components/ui/Input";
import { ConfirmDialog, Modal } from "../components/ui/Overlay";
import { PageHeader } from "../components/ui/PageHeader";
import { EmptyState, ErrorState, LoadingBlock } from "../components/ui/States";
import { StatusBadge } from "../components/ui/StatusBadge";
import { useAuth } from "../context/AuthContext";
import { useToast } from "../context/ToastContext";
import { api } from "../lib/api";
import { formatCurrency, formatDate, formatNumber, humanize } from "../lib/format";
import { EXTRA_LABELS } from "../lib/extraCharges";
import { href, navigate } from "../lib/router";
import { useAsync } from "../lib/useAsync";
import type { Bol, Carrier } from "../types";
import { ShipmentDrawer, weightTone } from "./ShipmentsPage";

export function ShipmentDetailPage({ shipmentId }: { shipmentId: string }) {
  const { can } = useAuth();
  const { showToast } = useToast();
  const state = useAsync(() => api.shipment(shipmentId), [shipmentId]);
  const [carriers, setCarriers] = useState<Carrier[]>([]);
  const [editing, setEditing] = useState(false);
  const [bolEditing, setBolEditing] = useState<Bol | "new" | null>(null);
  const [deleting, setDeleting] = useState<{ kind: "shipment" } | { kind: "bol"; bol: Bol } | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (editing && !carriers.length) api.carriers({ limit: 500 }).then((page) => setCarriers(page.items)).catch(() => undefined);
  }, [editing, carriers.length]);

  if (state.error && !state.data) {
    return (
      <>
        <PageHeader back={{ href: href("shipments"), label: "Shipments" }} title={shipmentId} />
        <Card><ErrorState message={state.error} onRetry={state.reload} /></Card>
      </>
    );
  }
  if (!state.data) return <Card><LoadingBlock rows={8} /></Card>;
  const shipment = state.data;

  async function confirmDelete() {
    if (!deleting) return;
    setBusy(true);
    try {
      if (deleting.kind === "shipment") {
        await api.deleteShipment(shipment.id);
        showToast(`Shipment ${shipment.id} deleted.`, "success");
        navigate("shipments");
        return;
      }
      await api.deleteBol(deleting.bol.id);
      showToast(`BOL ${deleting.bol.id} deleted.`, "success");
      void state.reload();
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Could not delete.", "error");
    } finally {
      setBusy(false);
      setDeleting(null);
    }
  }

  const reference = shipment.delivered_weight_kg || shipment.total_weight_kg || 0;
  const billedShare = reference ? Math.min(100, (shipment.billed_weight_kg / reference) * 100) : 0;

  return (
    <>
      <PageHeader
        back={{ href: href("shipments"), label: "Shipments" }}
        eyebrow={shipment.carrier_name}
        title={shipment.id}
        meta={<><Badge tone={shipment.status === "delivered" ? "good" : "info"}>{humanize(shipment.status)}</Badge><span className="text-xs text-slate-500">{shipment.lane}</span></>}
        actions={
          <>
            {can("bills:write") ? <LinkButton variant="secondary" href={href("intake", { shipment: shipment.id })} icon={<FileInput className="h-4 w-4" />}>Add invoice</LinkButton> : null}
            {can("shipments:write") ? <Button variant="secondary" icon={<Pencil className="h-4 w-4" />} onClick={() => setEditing(true)}>Edit</Button> : null}
            {can("records:delete") ? <Button variant="danger" icon={<Trash2 className="h-4 w-4" />} onClick={() => setDeleting({ kind: "shipment" })}>Delete</Button> : null}
          </>
        }
      />

      <div className="grid gap-6 xl:grid-cols-[1fr_360px]">
        <div className="grid content-start gap-6">
          <Card className="overflow-hidden">
            <CardHeader
              title="Bills of lading"
              description="Delivered weights the audit compares invoices against."
              actions={can("shipments:write") ? <Button size="sm" variant="secondary" icon={<Plus className="h-3.5 w-3.5" />} onClick={() => setBolEditing("new")}>Add BOL</Button> : null}
            />
            <DataTable
              minWidth={480}
              rows={shipment.bols}
              getRowId={(row) => row.id}
              columns={[
                { key: "id", header: "BOL", render: (row) => <span className="font-medium">{row.id}</span> },
                { key: "date", header: "Delivered", render: (row) => formatDate(row.delivery_date) },
                { key: "weight", header: "Weight", align: "right", render: (row) => <span className="tabular-nums">{formatNumber(row.actual_weight_kg, " kg")}</span> },
                { key: "notes", header: "Notes", hideOnMobile: true, render: (row) => <span className="text-xs text-slate-500">{row.notes ?? ""}</span> },
                {
                  key: "actions",
                  header: "",
                  align: "right",
                  render: (row) => (
                    <div className="flex justify-end gap-1">
                      {can("shipments:write") ? <Button size="icon" variant="ghost" aria-label={`Edit ${row.id}`} onClick={() => setBolEditing(row)}><Pencil className="h-4 w-4" /></Button> : null}
                      {can("records:delete") ? <Button size="icon" variant="ghost" aria-label={`Delete ${row.id}`} onClick={() => setDeleting({ kind: "bol", bol: row })}><Trash2 className="h-4 w-4 text-rose-600" /></Button> : null}
                    </div>
                  ),
                },
              ]}
              empty={<EmptyState compact title="No BOLs recorded" description="Without a BOL the audit cannot confirm delivered weight." />}
            />
          </Card>
          <Card className="overflow-hidden">
            <CardHeader title="Invoices on this shipment" description="Multiple invoices on one shipment are checked for cumulative over-billing." />
            <DataTable
              minWidth={520}
              rows={shipment.bills}
              getRowId={(row) => row.id}
              rowHref={(row) => href(`invoices/${encodeURIComponent(row.id)}`)}
              columns={[
                { key: "bill", header: "Invoice", render: (row) => <span className="font-semibold">{row.bill_number}</span> },
                { key: "date", header: "Date", render: (row) => formatDate(row.bill_date) },
                { key: "amount", header: "Amount", align: "right", render: (row) => <span className="tabular-nums">{formatCurrency(row.total_amount, true)}{row.line_count > 1 && row.on_shipment ? <span className="block text-xs text-slate-500 dark:text-zinc-400">{formatCurrency(row.on_shipment.amount_before_gst, true)} before GST for this shipment</span> : null}</span> },
                { key: "status", header: "Status", render: (row) => <StatusBadge status={row.status} /> },
              ]}
              empty={<EmptyState compact title="Not invoiced yet" description="Invoices that reference this shipment appear here." />}
            />
          </Card>
        </div>
        <div className="grid content-start gap-6">
          <Card>
            <CardHeader title="Weight reconciliation" />
            <CardBody className="grid gap-4">
              <div>
                <div className="flex justify-between text-xs text-slate-500"><span>Billed vs delivered</span><Badge tone={weightTone(shipment)}>{reference ? `${Math.round((shipment.billed_weight_kg / reference) * 100)}%` : "—"}</Badge></div>
                <div className="mt-2 h-2 overflow-hidden rounded-full bg-slate-100 dark:bg-white/10"><div className={`h-full rounded-full ${weightTone(shipment) === "danger" ? "bg-rose-500" : "bg-emerald-500"}`} style={{ width: `${billedShare}%` }} /></div>
              </div>
              <DescriptionList
                columns={1}
                items={[
                  ["Booked weight", formatNumber(shipment.total_weight_kg, " kg")],
                  ["Delivered (BOLs)", formatNumber(shipment.delivered_weight_kg, " kg")],
                  ["Billed so far", formatNumber(shipment.billed_weight_kg, " kg")],
                  ["Still unbilled", formatNumber(Math.max(0, reference - shipment.billed_weight_kg), " kg")],
                ]}
              />
            </CardBody>
          </Card>
          <Card>
            <CardHeader title="Details" />
            <CardBody>
              <DescriptionList
                columns={1}
                items={[
                  ["Carrier", shipment.carrier_name],
                  ["Contract", shipment.contract_id ? <a key="c" href={href("contracts", { q: shipment.contract_id })} className="text-emerald-700 hover:underline dark:text-accent">{shipment.contract_id}</a> : "Not linked"],
                  ["Lane", shipment.lane],
                  ["Shipped", formatDate(shipment.shipment_date)],
                  ["Volume", shipment.volume_m3 ? `${shipment.volume_m3} m³` : "Not recorded"],
                  ["Extra services used", shipment.extra_services?.map((type) => EXTRA_LABELS[type]).join(", ") || "None"],
                  ["Notes", shipment.notes ?? "—"],
                ]}
              />
            </CardBody>
          </Card>
        </div>
      </div>

      <ShipmentDrawer open={editing} shipment={shipment} carriers={carriers.length ? carriers : [{ id: shipment.carrier_id, name: shipment.carrier_name } as Carrier]} onClose={() => setEditing(false)} onSaved={() => void state.reload()} />
      <BolModal shipmentId={shipment.id} bol={bolEditing} onClose={() => setBolEditing(null)} onSaved={() => void state.reload()} />
      <ConfirmDialog
        open={Boolean(deleting)}
        title={deleting?.kind === "bol" ? "Delete this BOL?" : "Delete this shipment?"}
        subject={deleting?.kind === "bol" ? `${deleting.bol.id} · ${formatNumber(deleting.bol.actual_weight_kg, " kg")}` : `${shipment.id} · ${shipment.lane}`}
        description={deleting?.kind === "bol" ? "Invoices on this shipment may need a re-audit afterwards." : "Shipments with invoices cannot be deleted. Its BOLs are removed with it."}
        busy={busy}
        onConfirm={confirmDelete}
        onCancel={() => setDeleting(null)}
      />
    </>
  );
}

function BolModal({ shipmentId, bol, onClose, onSaved }: { shipmentId: string; bol: Bol | "new" | null; onClose: () => void; onSaved: () => void }) {
  const { showToast } = useToast();
  const [id, setId] = useState("");
  const [date, setDate] = useState("");
  const [weight, setWeight] = useState<number | null>(null);
  const [notes, setNotes] = useState("");
  const [touched, setTouched] = useState(false);
  const [busy, setBusy] = useState(false);
  const isNew = bol === "new";

  useEffect(() => {
    setTouched(false);
    if (bol === "new") {
      setId("");
      setDate("");
      setWeight(null);
      setNotes("");
    } else if (bol) {
      setId(bol.id);
      setDate(bol.delivery_date ?? "");
      setWeight(bol.actual_weight_kg);
      setNotes(bol.notes ?? "");
    }
  }, [bol]);

  const errors = { date: !date ? "Required." : null, weight: !weight || weight <= 0 ? "Must be above zero." : null };

  async function save() {
    setTouched(true);
    if (errors.date || errors.weight || !bol) return;
    setBusy(true);
    try {
      if (bol === "new") await api.createBol(shipmentId, { ...(id.trim() ? { id: id.trim().toUpperCase() } : {}), delivery_date: date, actual_weight_kg: weight!, notes: notes.trim() || null });
      else await api.updateBol(bol.id, { delivery_date: date, actual_weight_kg: weight!, notes: notes.trim() || null });
      showToast(isNew ? "BOL added." : "BOL updated.", "success");
      onSaved();
      onClose();
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Could not save the BOL.", "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open={Boolean(bol)}
      onClose={onClose}
      title={isNew ? "Add bill of lading" : `Edit ${id}`}
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button onClick={save} loading={busy}>{isNew ? "Add BOL" : "Save"}</Button></>}
    >
      <div className="grid gap-4 sm:grid-cols-2">
        {isNew ? <Input label="BOL number" value={id} onChange={(event) => setId(event.target.value)} hint="Leave blank to generate." wrapperClassName="sm:col-span-2" /> : null}
        <Input label="Delivered on" type="date" required value={date} onChange={(event) => setDate(event.target.value)} error={touched ? errors.date : null} className="dark:[color-scheme:dark]" />
        <NumberInput label="Actual weight (kg)" required min="0" value={weight} onValueChange={setWeight} error={touched ? errors.weight : null} />
        <Textarea label="Notes" rows={2} value={notes} onChange={(event) => setNotes(event.target.value)} wrapperClassName="sm:col-span-2" />
      </div>
    </Modal>
  );
}
