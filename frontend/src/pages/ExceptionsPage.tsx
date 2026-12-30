import { ArrowUpRight, ClipboardCheck, Clock3, FilterX, OctagonX, RefreshCw, RotateCcw } from "lucide-react";
import { useEffect, useState } from "react";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card, CardBody } from "../components/ui/Card";
import { DataTable, PaginationBar } from "../components/ui/DataTable";
import { FilterDate, FilterSelect, SearchInput, Toolbar } from "../components/ui/Toolbar";
import { BillBulkActions } from "../features/bulk/BulkActions";
import { useCarrierOptions } from "../lib/useCarriers";
import { useSelection } from "../lib/useSelection";
import { DescriptionList } from "../components/ui/DescriptionList";
import { PageHeader } from "../components/ui/PageHeader";
import { EmptyState, ErrorState, LoadingBlock } from "../components/ui/States";
import { Tabs } from "../components/ui/Tabs";
import { useAuth } from "../context/AuthContext";
import { useToast } from "../context/ToastContext";
import { FindingsList, IssueSummary } from "../features/bills/Findings";
import { RiskAssessmentCard } from "../features/scoring/RiskAssessmentCard";
import { billScope, SettlementSummary } from "../features/bills/BillLines";
import { ReviewPanel } from "../features/bills/ReviewPanel";
import { api } from "../lib/api";
import { formatCurrency, formatDate, formatNumber, formatPercent, formatRelative, humanize } from "../lib/format";
import { extraTotal } from "../lib/extraCharges";
import { href, replaceParams } from "../lib/router";
import { useAsync, useDebounced } from "../lib/useAsync";
import type { BillSummary, Issue } from "../types";

const PAGE_SIZE = 50;

export function ExceptionsPage({ params }: { params: URLSearchParams }) {
  const [tab, setTab] = useState(params.get("tab") === "failed" ? "failed" : "review");
  const [sort, setSort] = useState("-risk_score");
  const [q, setQ] = useState(params.get("q") ?? "");
  const [carrier, setCarrier] = useState(params.get("carrier") ?? "");
  const [from, setFrom] = useState(params.get("from") ?? "");
  const [to, setTo] = useState(params.get("to") ?? "");
  const [reviewOffset, setReviewOffset] = useState(0);
  const [failedOffset, setFailedOffset] = useState(0);
  const carriers = useCarrierOptions();
  const debouncedQ = useDebounced(q, 350);
  const filters = { q: debouncedQ || undefined, carrier_id: carrier || undefined, date_from: from || undefined, date_to: to || undefined };
  const filterKey = [debouncedQ, carrier, from, to].join("|");
  const review = useAsync(() => api.bills({ ...filters, status: ["awaiting_review"], sort, limit: PAGE_SIZE, offset: reviewOffset }), [filterKey, sort, reviewOffset]);
  const failed = useAsync(() => api.bills({ ...filters, status: ["failed"], sort: "created_at", limit: PAGE_SIZE, offset: failedOffset }), [filterKey, failedOffset]);
  const filtered = Boolean(debouncedQ || carrier || from || to);

  useEffect(() => {
    setReviewOffset(0);
    setFailedOffset(0);
  }, [filterKey, sort]);

  useEffect(() => {
    replaceParams({ tab: tab === "failed" ? "failed" : undefined, q: debouncedQ || undefined, carrier: carrier || undefined, from: from || undefined, to: to || undefined });
  }, [tab, debouncedQ, carrier, from, to]);

  const reloadAll = () => {
    void review.reload();
    void failed.reload();
  };

  return (
    <>
      <PageHeader
        eyebrow="Audit"
        title="Exceptions"
        description="Review held invoices by risk or age. Risk prioritizes investigation; it does not release payment holds."
        actions={<Button variant="secondary" onClick={reloadAll} icon={<RefreshCw className={`h-4 w-4 ${review.loading ? "animate-spin motion-reduce:animate-none" : ""}`} />}>Refresh</Button>}
      />
      <Card className="overflow-hidden">
        <Toolbar>
          <SearchInput value={q} onChange={setQ} placeholder="Search number, carrier, lane or shipment" className="lg:max-w-xs" />
          <FilterSelect label="Carrier" value={carrier} onChange={setCarrier}>
            <option value="">All carriers</option>
            {carriers.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
          </FilterSelect>
          <FilterDate label="Billed from" value={from} onChange={setFrom} />
          <FilterDate label="To" value={to} onChange={setTo} />
          {tab === "review" ? (
            <FilterSelect label="Order" value={sort} onChange={setSort}>
              <option value="-risk_score">Highest risk first</option>
              <option value="created_at">Oldest first</option>
              <option value="-total_amount">Largest amount first</option>
            </FilterSelect>
          ) : null}
          {filtered ? <Button variant="ghost" size="sm" icon={<FilterX className="h-3.5 w-3.5" />} onClick={() => { setQ(""); setCarrier(""); setFrom(""); setTo(""); }}>Clear</Button> : null}
        </Toolbar>
      </Card>
      <Tabs
        active={tab}
        onChange={setTab}
        tabs={[
          { id: "review", label: "Needs review", count: review.data?.total, icon: <ClipboardCheck className="h-4 w-4" /> },
          { id: "failed", label: "Failed audits", count: failed.data?.total, icon: <OctagonX className="h-4 w-4" /> },
        ]}
      />
      {tab === "review"
        ? <ReviewQueue state={review} onChanged={reloadAll} offset={reviewOffset} onOffset={setReviewOffset} resetKey={filterKey} filtered={filtered} />
        : <FailedList state={failed} onChanged={reloadAll} offset={failedOffset} onOffset={setFailedOffset} resetKey={filterKey} />}
    </>
  );
}

type PageState = ReturnType<typeof useAsync<Awaited<ReturnType<typeof api.bills>>>>;

type ListProps = { state: PageState; onChanged: () => void; offset: number; onOffset: (offset: number) => void; resetKey: string };

function ReviewQueue({ state, onChanged, offset, onOffset, resetKey, filtered }: ListProps & { filtered: boolean }) {
  const { can } = useAuth();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const rows = state.data?.items ?? [];
  const canBulk = can("bills:review");
  const selection = useSelection(resetKey);
  const pageIds = rows.map((row) => row.id);
  const allOnPage = pageIds.length > 0 && pageIds.every((id) => selection.selected.has(id));
  const toggle = (id: string) => {
    const next = new Set(selection.selected);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    selection.setSelected(next);
  };
  const selectedSummary = rows.find((row) => row.id === selectedId) ?? rows[0] ?? null;
  const detail = useAsync(() => (selectedSummary ? api.bill(selectedSummary.id) : Promise.resolve(null)), [selectedSummary?.id]);

  if (state.error && !state.data) return <Card><ErrorState message={state.error} onRetry={state.reload} /></Card>;
  if (!state.data) return <Card><LoadingBlock rows={6} /></Card>;
  if (!rows.length) {
    return (
      <Card>
        {filtered
          ? <EmptyState icon={<FilterX className="h-5 w-5" />} title="No held invoices match these filters" description="Change or clear the filters to see the rest of the queue." />
          : <EmptyState icon={<ClipboardCheck className="h-5 w-5" />} title="The review queue is clear" description="No invoices are waiting for a decision. New exceptions appear here as audits finish." />}
      </Card>
    );
  }

  const bill = detail.data;
  const findings = ((bill?.evidence?.findings ?? []) as Issue[]);
  const totalExposure = rows.reduce((sum, row) => sum + row.total_amount, 0);

  return (
    <div className="grid gap-5 xl:grid-cols-[400px_1fr]">
      <Card className="self-start overflow-hidden">
        {canBulk ? (
          <BillBulkActions selected={selection.selected} onClear={selection.clear} onDone={() => { setSelectedId(null); onChanged(); }} actions={["approve", "approve_payable", "dispute", "reject", "reaudit"]} />
        ) : null}
        <div className="flex items-center justify-between gap-3 border-b border-slate-200 px-4 py-3 text-xs text-slate-500 dark:border-white/10 dark:text-zinc-400">
          <span className="flex items-center gap-3">
            {canBulk ? (
              <input
                type="checkbox"
                aria-label={allOnPage ? "Deselect all on this page" : "Select all on this page"}
                checked={allOnPage}
                onChange={() => {
                  const next = new Set(selection.selected);
                  for (const id of pageIds) {
                    if (allOnPage) next.delete(id);
                    else next.add(id);
                  }
                  selection.setSelected(next);
                }}
                className="h-4 w-4 cursor-pointer accent-emerald-600 dark:accent-emerald-400"
              />
            ) : null}
            {state.data.total} waiting
          </span>
          <span>This page {formatCurrency(totalExposure)}</span>
        </div>
        <ul className="max-h-[70vh] overflow-y-auto">
          {rows.map((row) => {
            const active = row.id === selectedSummary?.id;
            return (
              <li key={row.id} className="relative">
                {canBulk ? (
                  <input
                    type="checkbox"
                    aria-label={`Select ${row.bill_number}`}
                    checked={selection.selected.has(row.id)}
                    onChange={() => toggle(row.id)}
                    className="absolute left-4 top-[18px] z-10 h-4 w-4 cursor-pointer accent-emerald-600 dark:accent-emerald-400"
                  />
                ) : null}
                <button
                  onClick={() => setSelectedId(row.id)}
                  aria-current={active ? "true" : undefined}
                  className={`w-full border-b border-slate-100 p-4 ${canBulk ? "pl-11" : ""} text-left transition last:border-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-emerald-500 dark:border-white/5 ${active ? "bg-amber-50/80 dark:bg-amber-400/[0.07]" : "hover:bg-slate-50 dark:hover:bg-white/[0.03]"}`}
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <p className="truncate font-semibold">{row.bill_number}</p><span className="text-xs text-slate-500">{row.risk_score == null ? "Not scored" : `Risk ${row.risk_score}/100`}</span>
                      <p className="truncate text-xs text-slate-500 dark:text-zinc-400">{row.carrier_name}</p>
                    </div>
                    <span className="shrink-0 text-right">
                      <span className="block text-sm font-semibold tabular-nums">{formatCurrency(row.total_amount)}</span>
                      <span className="flex items-center justify-end gap-1 text-[11px] text-amber-700 dark:text-amber-300"><Clock3 className="h-3 w-3" />{formatRelative(row.created_at)}</span>
                    </span>
                  </div>
                  <div className="mt-2"><IssueSummary issues={row.issues} count={row.issue_count} /></div>
                </button>
              </li>
            );
          })}
        </ul>
        <PaginationBar total={state.data.total} limit={PAGE_SIZE} offset={offset} onChange={onOffset} count={rows.length} />
      </Card>

      {selectedSummary ? (
        <Card className="overflow-hidden">
          <div className="border-b border-slate-200 bg-gradient-to-r from-amber-50 to-white p-5 dark:border-white/10 dark:from-amber-400/[0.06] dark:to-transparent">
            <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-start">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2"><Badge tone="warn">Needs decision</Badge>{bill?.confidence_score != null ? <Badge>Confidence {formatPercent(bill.confidence_score)}</Badge> : null}</div>
                <h2 className="mt-3 break-words text-xl font-semibold">{selectedSummary.bill_number}</h2>
                <p className="mt-1 text-sm text-slate-500 dark:text-zinc-400">{selectedSummary.carrier_name} · {billScope(selectedSummary)} · {formatDate(selectedSummary.bill_date)}</p>
              </div>
              <div className="sm:text-right">
                <p className="text-xs text-slate-500">Invoice total</p>
                <p className="mt-1 text-2xl font-semibold tabular-nums">{formatCurrency(selectedSummary.total_amount, true)}</p>
                <a href={href(`invoices/${encodeURIComponent(selectedSummary.id)}`)} className="mt-1 inline-flex items-center gap-1 text-xs font-semibold text-emerald-700 hover:underline dark:text-accent">Full details <ArrowUpRight className="h-3 w-3" /></a>
              </div>
            </div>
          </div>
          <CardBody className="grid gap-6">
            {detail.loading && !bill ? <LoadingBlock rows={6} /> : null}
            {bill ? (
              <>
                <div>
                  <h3 className="text-sm font-semibold">Why it paused</h3>
                  <p className="mt-2 rounded-xl border border-amber-200 bg-amber-50/60 p-4 text-sm leading-6 text-amber-950 dark:border-amber-400/20 dark:bg-amber-400/[0.06] dark:text-amber-50">
                    {bill.decision_reason || "Confidence fell below the automatic approval threshold."}
                  </p>
                </div>
                <DescriptionList
                  columns={4}
                  items={[
                    ["Weight", formatNumber(bill.billed_weight_kg, " kg")],
                    ["Rate", bill.rate_per_kg != null ? `${formatCurrency(bill.rate_per_kg, true)}/kg` : bill.billing_unit === "FTL" ? "FTL" : "—"],
                    [bill.extra_charges?.length ? "Base + fuel + extras" : "Base + fuel", formatCurrency((bill.base_charge ?? 0) + (bill.fuel_surcharge ?? 0) + extraTotal(bill.extra_charges), true)],
                    ["GST", formatCurrency(bill.gst_amount, true)],
                    ...(bill.lines.length > 1 ? [["Covers", `${bill.lines.length} lorry receipts`] as [string, string]] : [
                      ["Contract", bill.evidence?.chosen_contract?.id ?? "None"],
                      ["Shipment", bill.shipment_reference ?? "None"],
                      ["Billed earlier", formatNumber(bill.evidence?.prior_billed_weight ?? 0, " kg")],
                    ] as Array<[string, string]>),
                    ["Decision", humanize(bill.decision)],
                  ]}
                />
                <div className="rounded-xl border border-slate-200 p-4 dark:border-white/10">
                  <h3 className="mb-3 text-sm font-semibold">What to pay</h3>
                  <SettlementSummary bill={bill} />
                </div>
                <div>
                  <h3 className="mb-2 text-sm font-semibold">Findings</h3>
                  <FindingsList findings={findings} />
                </div>
                <RiskAssessmentCard evidence={bill.evidence ?? {}} />
                {can("bills:review") ? (
                  <div className="border-t border-slate-200 pt-5 dark:border-white/10">
                    <ReviewPanel
                      bill={bill}
                      onDone={() => {
                        const index = rows.findIndex((row) => row.id === bill.id);
                        setSelectedId(rows[index + 1]?.id ?? rows[index - 1]?.id ?? null);
                        onChanged();
                      }}
                    />
                  </div>
                ) : (
                  <p className="text-sm text-slate-500">You have read-only access. A reviewer or admin must decide this invoice.</p>
                )}
              </>
            ) : null}
          </CardBody>
        </Card>
      ) : null}
    </div>
  );
}

function FailedList({ state, onChanged, offset, onOffset, resetKey }: ListProps) {
  const { can } = useAuth();
  const canBulk = can("bills:reaudit") || can("bills:delete");
  const selection = useSelection(resetKey);
  const { showToast } = useToast();
  const [busy, setBusy] = useState<string | null>(null);

  async function reaudit(row: BillSummary) {
    setBusy(row.id);
    try {
      await api.reauditBill(row.id);
      showToast(`${row.bill_number} queued for a fresh audit.`, "success");
      onChanged();
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Could not re-audit.", "error");
    } finally {
      setBusy(null);
    }
  }

  return (
    <Card className="overflow-hidden">
      {canBulk ? <BillBulkActions selected={selection.selected} onClear={selection.clear} onDone={onChanged} actions={["reaudit", "delete"]} /> : null}
      <DataTable
        selection={canBulk ? { selected: selection.selected, onChange: selection.setSelected } : undefined}
        pagination={state.data ? { total: state.data.total, limit: PAGE_SIZE, offset, onChange: onOffset } : undefined}
        rows={state.data?.items ?? []}
        loading={state.loading}
        error={state.error}
        onRetry={state.reload}
        getRowId={(row) => row.id}
        rowHref={(row) => href(`invoices/${encodeURIComponent(row.id)}`)}
        columns={[
          { key: "bill", header: "Invoice", render: (row) => <div><p className="font-semibold">{row.bill_number}</p><p className="text-xs text-slate-500">{row.carrier_name}</p></div> },
          { key: "date", header: "Received", hideOnMobile: true, render: (row) => formatRelative(row.created_at) },
          { key: "issue", header: "Error", className: "max-w-[260px]", render: (row) => <IssueSummary issues={row.issues} count={row.issue_count} /> },
          { key: "amount", header: "Amount", align: "right", render: (row) => <span className="tabular-nums">{formatCurrency(row.total_amount, true)}</span> },
          {
            key: "action",
            header: "",
            align: "right",
            render: (row) =>
              can("bills:reaudit") ? (
                <Button size="sm" variant="secondary" loading={busy === row.id} icon={<RotateCcw className="h-3.5 w-3.5" />} onClick={(event) => { event.stopPropagation(); void reaudit(row); }}>Re-audit</Button>
              ) : null,
          },
        ]}
        empty={<EmptyState icon={<OctagonX className="h-5 w-5" />} title="No failed audits" description="Audits that hit an unexpected error appear here so they can be corrected and re-run." />}
      />
    </Card>
  );
}
