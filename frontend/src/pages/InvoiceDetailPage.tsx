import { Clock3, FileWarning, Pencil, RotateCcw, ShieldCheck, Trash2, User } from "lucide-react";
import { useState } from "react";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card, CardBody, CardHeader } from "../components/ui/Card";
import { DescriptionList } from "../components/ui/DescriptionList";
import { ConfirmDialog } from "../components/ui/Overlay";
import { PageHeader } from "../components/ui/PageHeader";
import { ErrorState, LoadingBlock, Notice } from "../components/ui/States";
import { StatusBadge } from "../components/ui/StatusBadge";
import { Tabs } from "../components/ui/Tabs";
import { useAuth } from "../context/AuthContext";
import { useToast } from "../context/ToastContext";
import { BillLinesTable, SettlementSummary } from "../features/bills/BillLines";
import { BillEditDrawer, EDITABLE_STATUSES } from "../features/bills/BillEditDrawer";
import { FindingsList } from "../features/bills/Findings";
import { ResolveDisputeModal } from "../features/bills/ResolveDisputeModal";
import { RiskAssessmentCard } from "../features/scoring/RiskAssessmentCard";
import { ReviewPanel } from "../features/bills/ReviewPanel";
import { api } from "../lib/api";
import { formatCurrency, formatDate, formatDateTime, formatDuration, formatNumber, formatPercent, humanize } from "../lib/format";
import { href, navigate } from "../lib/router";
import { EXTRA_LABELS } from "../lib/extraCharges";
import { weightRange } from "../lib/rates";
import { useAsync, usePolling } from "../lib/useAsync";
import type { AuditEvent, Bill, Issue, RateRow } from "../types";

export function InvoiceDetailPage({ billId }: { billId: string }) {
  const { can } = useAuth();
  const { showToast } = useToast();
  const [tab, setTab] = useState("summary");
  const [editing, setEditing] = useState(false);
  const [resolving, setResolving] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [busy, setBusy] = useState<"delete" | "reaudit" | null>(null);

  const bill = useAsync(() => api.bill(billId), [billId]);
  const audit = useAsync(() => api.audit(billId), [billId]);
  const reloadAll = () => {
    void bill.reload();
    void audit.reload();
  };
  const inFlight = bill.data?.status === "pending" || bill.data?.status === "processing";
  const polling = usePolling(reloadAll, 3000, inFlight, 5 * 60_000);

  if (bill.error && !bill.data) {
    return (
      <>
        <PageHeader back={{ href: href("invoices"), label: "Invoices" }} title={billId} />
        <Card><ErrorState message={bill.error} onRetry={bill.reload} /></Card>
      </>
    );
  }
  if (!bill.data) return <Card><LoadingBlock rows={10} /></Card>;

  const data = bill.data;
  const evidence = data.evidence ?? {};
  const findings = (evidence.findings ?? []) as Issue[];
  const problems = findings.filter((item) => item.severity !== "ok");
  const canEdit = can("bills:write") && EDITABLE_STATUSES.includes(data.status);
  const canReaudit = can("bills:reaudit") && !inFlight;
  const canDelete = can("bills:delete") && data.status !== "processing";

  async function reaudit() {
    setBusy("reaudit");
    try {
      await api.reauditBill(data.id);
      showToast(`${data.bill_number} queued for a fresh audit.`, "success");
      reloadAll();
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Could not re-audit.", "error");
    } finally {
      setBusy(null);
    }
  }

  async function remove() {
    setBusy("delete");
    try {
      await api.deleteBill(data.id);
      showToast(`${data.bill_number} deleted.`, "success");
      navigate("invoices");
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Could not delete.", "error");
      setBusy(null);
      setConfirmDelete(false);
    }
  }

  return (
    <>
      <PageHeader
        back={{ href: href("invoices"), label: "Invoices" }}
        eyebrow={data.carrier_name}
        title={data.bill_number}
        meta={
          <>
            <StatusBadge status={data.status} />
            {data.decision ? <Badge>Decision: {humanize(data.decision)}</Badge> : null}
            {data.confidence_score != null ? <Badge>Confidence {formatPercent(data.confidence_score)}</Badge> : null}
            <span className="text-xs text-slate-500 dark:text-zinc-400">{data.id}</span>
          </>
        }
        actions={
          <>
            {canReaudit ? <Button variant="secondary" loading={busy === "reaudit"} onClick={reaudit} icon={<RotateCcw className="h-4 w-4" />}>Re-audit</Button> : null}
            {canEdit ? <Button variant="secondary" onClick={() => setEditing(true)} icon={<Pencil className="h-4 w-4" />}>Edit</Button> : null}
            {canDelete ? <Button variant="danger" onClick={() => setConfirmDelete(true)} icon={<Trash2 className="h-4 w-4" />}>Delete</Button> : null}
            {data.status === "disputed" && can("bills:review") ? <Button onClick={() => setResolving(true)} icon={<ShieldCheck className="h-4 w-4" />}>Resolve dispute</Button> : null}
          </>
        }
      />

      {inFlight && polling.stalled ? (
        <Notice tone="warning" action={<Button size="sm" variant="secondary" onClick={polling.resume}>Check again</Button>}>
          Still queued after 5 minutes. The audit worker may be starting or busy.
        </Notice>
      ) : inFlight ? (
        <p className="flex items-center gap-2 rounded-xl border border-sky-200 bg-sky-50 px-4 py-3 text-sm text-sky-800 dark:border-sky-400/20 dark:bg-sky-400/10 dark:text-sky-100">
          <Clock3 className="h-4 w-4" /> The audit is running. This page updates automatically.
        </p>
      ) : null}
      {data.status === "failed" ? (
        <p className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800 dark:border-rose-400/20 dark:bg-rose-400/10 dark:text-rose-100">
          <FileWarning className="mt-0.5 h-4 w-4 shrink-0" />
          <span>The audit could not finish{evidence.agent_error ? `: ${String(evidence.agent_error)}` : "."} Correct the invoice if needed, then re-audit.</span>
        </p>
      ) : null}

      <div className="grid gap-6 xl:grid-cols-[1fr_380px]">
        <div className="grid content-start gap-6">
          <Card className="overflow-hidden">
            <div className="px-5 pt-2">
              <Tabs
                active={tab}
                onChange={setTab}
                tabs={[
                  { id: "summary", label: "Summary", count: problems.length || undefined },
                  ...(data.lines.length > 1 ? [{ id: "lines", label: "Lorry receipts", count: data.lines.length }] : [{ id: "evidence", label: "Evidence" }]),
                  { id: "audit", label: "Audit trail", count: audit.data?.length },
                ]}
              />
            </div>
            <CardBody>
              {tab === "summary" ? <SummaryTab bill={data} findings={findings} /> : null}
              {tab === "lines" ? <BillLinesTable bill={data} /> : null}
              {tab === "evidence" ? <EvidenceTab bill={data} /> : null}
              {tab === "audit" ? <AuditTrail events={audit.data ?? []} loading={audit.loading} error={audit.error} /> : null}
            </CardBody>
          </Card>
        </div>

        <div className="grid content-start gap-6">
          <Card>
            <CardHeader title="What to pay" description="What your contracts and shipment records support." />
            <CardBody><SettlementSummary bill={data} /></CardBody>
          </Card>
          <RiskAssessmentCard evidence={evidence} />
          <Card>
            <CardHeader title="Charges" />
            <CardBody className="grid gap-2 text-sm">
              {[
                ["Base charge", data.base_charge],
                ["Fuel surcharge", data.fuel_surcharge],
                ...(data.extra_charges ?? []).map((extra) => [EXTRA_LABELS[extra.type] ?? humanize(extra.type), extra.amount]),
                ["GST", data.gst_amount],
              ].map(([label, value], index) => (
                <div key={`${label}-${index}`} className="flex justify-between"><span className="text-slate-500 dark:text-zinc-400">{label}</span><span className="tabular-nums">{formatCurrency(value as number | null, true)}</span></div>
              ))}
              <div className="mt-1 flex justify-between border-t border-slate-200 pt-3 font-semibold dark:border-white/10"><span>Invoice total</span><span className="tabular-nums">{formatCurrency(data.total_amount, true)}</span></div>
              {data.approved_amount != null ? (
                <div className="flex justify-between font-semibold text-emerald-700 dark:text-emerald-300"><span>Approved to pay</span><span className="tabular-nums">{formatCurrency(data.approved_amount, true)}</span></div>
              ) : null}
              {data.approved_amount != null && data.approved_amount < data.total_amount ? (
                <div className="flex justify-between text-xs text-slate-500"><span>{data.resolution ? "Recovered" : "Left unpaid"}</span><span className="tabular-nums">{formatCurrency(data.total_amount - data.approved_amount, true)}</span></div>
              ) : null}
            </CardBody>
          </Card>

          {data.status === "awaiting_review" && can("bills:review") ? (
            <Card className="border-amber-200 dark:border-amber-400/20">
              <CardHeader title="Your decision" description="Approve to pay, dispute to send back to the carrier, or reject outright." />
              <CardBody><ReviewPanel bill={data} onDone={reloadAll} /></CardBody>
            </Card>
          ) : null}

          {data.reviewer_decision || data.resolution ? (
            <Card>
              <CardHeader title="Human decisions" />
              <CardBody className="grid gap-4 text-sm">
                {data.reviewer_decision ? (
                  <div>
                    <p className="flex items-center gap-2 font-medium"><User className="h-4 w-4 text-slate-400" /> {humanize(data.reviewer_decision)} by {data.reviewed_by ?? "unknown"}</p>
                    <p className="mt-1 text-xs text-slate-500 dark:text-zinc-400">{formatDateTime(data.reviewed_at)}</p>
                    {data.reviewer_notes ? <p className="mt-2 rounded-lg bg-slate-50 p-3 text-slate-600 dark:bg-white/5 dark:text-zinc-300">{data.reviewer_notes}</p> : null}
                  </div>
                ) : null}
                {data.resolution ? (
                  <div>
                    <p className="flex items-center gap-2 font-medium"><ShieldCheck className="h-4 w-4 text-slate-400" /> Dispute: {humanize(data.resolution)} by {data.resolved_by ?? "unknown"}</p>
                    <p className="mt-1 text-xs text-slate-500 dark:text-zinc-400">{formatDateTime(data.resolved_at)}</p>
                    {data.resolution_notes ? <p className="mt-2 rounded-lg bg-slate-50 p-3 text-slate-600 dark:bg-white/5 dark:text-zinc-300">{data.resolution_notes}</p> : null}
                  </div>
                ) : null}
              </CardBody>
            </Card>
          ) : null}

          <Card>
            <CardHeader title="Processing" />
            <CardBody>
              <DescriptionList
                columns={1}
                items={[
                  ["Received", formatDateTime(data.created_at)],
                  ["Audit started", formatDateTime(data.processing_started_at)],
                  ["Audit finished", formatDateTime(data.processing_completed_at)],
                  [
                    "Duration",
                    data.processing_started_at && data.processing_completed_at
                      ? formatDuration((new Date(`${data.processing_completed_at}`).getTime() - new Date(`${data.processing_started_at}`).getTime()) / 1000)
                      : "—",
                  ],
                  ["Correlation ID", <span key="c" className="break-all font-mono text-xs">{data.correlation_id ?? "—"}</span>],
                ]}
              />
            </CardBody>
          </Card>
        </div>
      </div>

      <BillEditDrawer bill={editing ? data : null} onClose={() => setEditing(false)} onSaved={() => reloadAll()} />
      {resolving ? <ResolveDisputeModal bill={data} onClose={() => setResolving(false)} onResolved={reloadAll} /> : null}
      <ConfirmDialog
        open={confirmDelete}
        title="Delete this invoice?"
        subject={`${data.bill_number} · ${data.carrier_name} · ${formatCurrency(data.total_amount, true)}`}
        description="The invoice and its audit trail are permanently removed."
        busy={busy === "delete"}
        onConfirm={remove}
        onCancel={() => setConfirmDelete(false)}
      />
    </>
  );
}

function SummaryTab({ bill, findings }: { bill: Bill; findings: Issue[] }) {
  const many = bill.lines.length > 1;
  const [line] = bill.lines;
  return (
    <div className="grid gap-6">
      <DescriptionList
        columns={4}
        items={many ? [
          ["Bill date", formatDate(bill.bill_date)],
          ["Covers", `${bill.lines.length} lorry receipts`],
          ["Lane", bill.lane ?? `${new Set(bill.lines.map((item) => item.lane)).size} lanes`],
          ["Carrier ID", bill.carrier_id ?? "Unresolved"],
          ["Billed weight", formatNumber(bill.billed_weight_kg, " kg")],
          ["Idempotency key", bill.idempotency_key ?? "—"],
        ] : [
          ["Bill date", formatDate(bill.bill_date)],
          ["Lane", bill.lane],
          ["LR number", line?.lr_number ?? "—"],
          ["Vehicle", line?.vehicle_number ?? "—"],
          ["Shipment", bill.shipment_reference ? <a key="s" className="text-emerald-700 hover:underline dark:text-accent" href={href(`shipments/${encodeURIComponent(bill.shipment_reference)}`)}>{bill.shipment_reference}</a> : "—"],
          ["Carrier ID", bill.carrier_id ?? "Unresolved"],
          ["Billed weight", formatNumber(bill.billed_weight_kg, " kg")],
          ["Billing unit", bill.billing_unit === "FTL" ? "Full truckload" : "Per kg"],
          ["Rate", bill.rate_per_kg != null ? `${formatCurrency(bill.rate_per_kg, true)}/kg` : "—"],
          ["Idempotency key", bill.idempotency_key ?? "—"],
        ]}
      />
      <div>
        <h3 className="text-sm font-semibold">Why this outcome</h3>
        <p className="mt-2 rounded-xl border border-slate-200 bg-slate-50/60 p-4 text-sm leading-6 text-slate-700 dark:border-white/10 dark:bg-white/[0.03] dark:text-zinc-200">
          {bill.decision_reason || "The audit has not produced an explanation yet."}
        </p>
      </div>
      <div>
        <h3 className="mb-2 text-sm font-semibold">Audit checks</h3>
        <FindingsList findings={findings} emptyText="Checks appear once the audit completes." />
      </div>
    </div>
  );
}

function RateRowView({ row }: { row: RateRow }) {
  return (
    <DescriptionList
      columns={3}
      items={[
        ["Lane", row.lane],
        ["Unit", row.unit === "FTL" ? "FTL" : "kg"],
        [row.unit === "FTL" ? "Rate per truck" : "Rate per kg", row.unit === "FTL" ? formatCurrency(row.rate_per_unit) : formatCurrency(row.rate_per_kg, true)],
        ["Weight slab", weightRange(row) ?? "Any weight"],
        ["Minimum charge", formatCurrency(row.min_charge)],
        ["Fuel surcharge", `${row.fuel_surcharge_percent}%${row.revised_on ? ` → ${row.revised_fuel_surcharge_percent}% from ${formatDate(row.revised_on)}` : ""}`],
        ["GST", row.gst_percent != null ? `${row.gst_percent}%` : "Any valid rate"],
      ]}
    />
  );
}

function EvidenceTab({ bill }: { bill: Bill }) {
  const evidence = bill.evidence ?? {};
  const contract = evidence.chosen_contract;
  const shipment = evidence.shipment as Record<string, unknown> | null | undefined;
  const anomalies = (evidence.graph_anomalies ?? []) as Issue[];
  const priorIds = (evidence.prior_bill_ids ?? []) as string[];
  return (
    <div className="grid gap-6">
      <section>
        <h3 className="text-sm font-semibold">Contract applied</h3>
        {contract ? (
          <div className="mt-3 rounded-xl border border-slate-200 p-4 dark:border-white/10">
            <p className="text-sm font-semibold">
              <a className="text-emerald-700 hover:underline dark:text-accent" href={href("contracts", { q: contract.id })}>{contract.id}</a>
              {contract.effective_date ? <span className="ml-2 text-xs font-normal text-slate-500">{formatDate(contract.effective_date)} – {formatDate(contract.expiry_date)}</span> : null}
            </p>
            {contract.notes ? <p className="mt-1 text-xs text-slate-500 dark:text-zinc-400">{contract.notes}</p> : null}
            {contract.matched_rate_row ? <div className="mt-4"><RateRowView row={contract.matched_rate_row} /></div> : null}
          </div>
        ) : (
          <p className="mt-2 text-sm text-slate-500 dark:text-zinc-400">No contract was applied.</p>
        )}
        {evidence.ambiguity_note ? <p className="mt-2 text-xs text-slate-500 dark:text-zinc-400">Contract choice: {evidence.ambiguity_note}</p> : null}
      </section>
      <section>
        <h3 className="text-sm font-semibold">Shipment and delivery</h3>
        {shipment ? (
          <div className="mt-3 grid gap-4 rounded-xl border border-slate-200 p-4 dark:border-white/10">
            <DescriptionList
              columns={4}
              items={[
                ["Shipment", String(shipment.id ?? bill.shipment_reference ?? "—")],
                ["Shipped", formatDate(shipment.shipment_date as string | undefined)],
                ["Total weight", formatNumber(shipment.total_weight_kg as number | undefined, " kg")],
                ["Status", humanize(shipment.status as string | undefined)],
                ["BOLs", String(evidence.bols_count ?? evidence.bols?.length ?? 0)],
                ["Billed earlier", formatNumber(evidence.prior_billed_weight ?? 0, " kg")],
              ]}
            />
            {evidence.bols?.length ? (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[420px] text-sm">
                  <thead className="text-left text-[11px] uppercase tracking-wide text-slate-400"><tr><th className="py-1.5">BOL</th><th>Delivered</th><th className="text-right">Weight</th></tr></thead>
                  <tbody>
                    {evidence.bols.map((bol, index) => (
                      <tr key={String(bol.id ?? index)} className="border-t border-slate-100 dark:border-white/5">
                        <td className="py-2 font-medium">{String(bol.id ?? "—")}</td>
                        <td>{formatDate(bol.delivery_date as string | undefined)}</td>
                        <td className="text-right tabular-nums">{formatNumber(bol.actual_weight_kg as number | undefined, " kg")}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : null}
            {priorIds.length ? (
              <p className="text-xs text-slate-500 dark:text-zinc-400">
                Earlier invoices on this shipment:{" "}
                {priorIds.map((id, index) => (
                  <span key={id}>
                    {index ? ", " : ""}
                    <a className="text-emerald-700 hover:underline dark:text-accent" href={href(`invoices/${encodeURIComponent(id)}`)}>{id}</a>
                  </span>
                ))}
              </p>
            ) : null}
          </div>
        ) : (
          <p className="mt-2 text-sm text-slate-500 dark:text-zinc-400">No shipment evidence is linked, so weight cannot be verified against a BOL.</p>
        )}
      </section>
      <section>
        <h3 className="mb-2 text-sm font-semibold">Graph anomalies</h3>
        <FindingsList findings={anomalies} emptyText="The evidence graph found no anomalies." />
      </section>
    </div>
  );
}

const eventLabels: Record<string, string> = {
  bill_ingested: "Invoice received",
  load_context_start: "Audit started",
  context_loaded: "Evidence gathered",
  validation_complete: "Checks completed",
  contract_ambiguity_resolved: "Contract selected",
  contracts_chosen: "Contracts selected",
  ambiguity_resolution_skipped: "Contract selection skipped",
  decision_made: "Decision made",
  reviewer_decision_submitted: "Reviewer decision submitted",
  human_review_received: "Review applied",
  finalized: "Audit finalized",
  agent_error: "Audit failed",
  reaudit_requested: "Re-audit requested",
  bill_edited: "Invoice edited",
  dispute_resolved: "Dispute resolved",
  carrier_name_matched: "Carrier matched by name",
  graph_anomalies_unavailable: "Evidence graph unavailable",
  agent_retry_scheduled: "Audit retry scheduled",
  review_resume_failed: "Review could not be applied",
};

function AuditTrail({ events, loading, error }: { events: AuditEvent[]; loading: boolean; error: string | null }) {
  if (error && !events.length) return <p className="text-sm text-rose-600">{error}</p>;
  if (loading && !events.length) return <LoadingBlock rows={5} />;
  if (!events.length) return <p className="text-sm text-slate-500">No events yet.</p>;
  return (
    <ol className="grid">
      {events.map((event, index) => {
        const detail = event.detail ?? {};
        const summary = ["decision", "reviewer_decision", "chosen", "outcome", "error", "reasoning", "notes", "changes"]
          .filter((key) => detail[key] != null && detail[key] !== "")
          .map((key) => `${humanize(key)}: ${typeof detail[key] === "object" ? JSON.stringify(detail[key]) : String(detail[key])}`)
          .join(" · ");
        return (
          <li key={`${event.event}-${index}`} className="grid grid-cols-[20px_1fr] gap-3">
            <div className="flex flex-col items-center">
              <span className={`mt-1.5 h-2.5 w-2.5 rounded-full ${event.event === "agent_error" ? "bg-rose-500" : event.actor ? "bg-forest-800 dark:bg-accent" : "bg-emerald-500"}`} />
              {index < events.length - 1 ? <span className="w-px flex-1 bg-slate-200 dark:bg-white/10" /> : null}
            </div>
            <div className="pb-5">
              <p className="text-sm font-medium">{eventLabels[event.event] ?? humanize(event.event)}</p>
              <p className="mt-0.5 text-xs text-slate-500 dark:text-zinc-400">
                {formatDateTime(event.created_at)}
                {event.actor ? <> · <span className="font-medium text-slate-700 dark:text-zinc-200">{event.actor}</span></> : " · system"}
              </p>
              {summary ? <p className="mt-1 break-words text-xs leading-5 text-slate-600 dark:text-zinc-300">{summary}</p> : null}
            </div>
          </li>
        );
      })}
    </ol>
  );
}
