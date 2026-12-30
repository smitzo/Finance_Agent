import { FilterX, RefreshCw, ShieldAlert, ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { DataTable, type Column } from "../components/ui/DataTable";
import { KpiCard } from "../components/ui/KpiCard";
import { PageHeader } from "../components/ui/PageHeader";
import { EmptyState } from "../components/ui/States";
import { Segmented } from "../components/ui/Tabs";
import { FilterDate, FilterSelect, SearchInput, Toolbar } from "../components/ui/Toolbar";
import { BillBulkActions } from "../features/bulk/BulkActions";
import { useCarrierOptions } from "../lib/useCarriers";
import { useSelection } from "../lib/useSelection";
import { useAuth } from "../context/AuthContext";
import { IssueSummary } from "../features/bills/Findings";
import { ResolveDisputeModal } from "../features/bills/ResolveDisputeModal";
import { api } from "../lib/api";
import { formatCompactCurrency, formatCurrency, formatDate, formatRelative, humanize } from "../lib/format";
import { href } from "../lib/router";
import { useAsync, useDebounced } from "../lib/useAsync";
import type { BillSummary } from "../types";

const PAGE_SIZE = 50;

export function DisputesPage() {
  const { can } = useAuth();
  const [view, setView] = useState<"open" | "resolved">("open");
  const [offset, setOffset] = useState(0);
  const [resolving, setResolving] = useState<BillSummary | null>(null);
  const [q, setQ] = useState("");
  const [carrier, setCarrier] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const carriers = useCarrierOptions();
  const debouncedQ = useDebounced(q, 350);
  const filterKey = [debouncedQ, carrier, from, to].join("|");
  const filters = { q: debouncedQ || undefined, carrier_id: carrier || undefined, date_from: from || undefined, date_to: to || undefined };
  const filtered = Boolean(debouncedQ || carrier || from || to);
  useEffect(() => setOffset(0), [filterKey, view]);
  const selection = useSelection(`${filterKey}|${view}`);
  const canBulk = can("bills:reaudit") || can("bills:delete");

  const open = useAsync(() => api.bills({ ...filters, status: ["disputed"], sort: "created_at", limit: PAGE_SIZE, offset: view === "open" ? offset : 0 }), [filterKey, view, offset]);
  const metrics = useAsync(() => api.metrics(), []);
  // Resolved disputes: approved or rejected bills with a recorded resolution.
  const resolved = useAsync(
    () => (view === "resolved" ? api.bills({ ...filters, status: ["approved", "rejected"], resolved: true, sort: "-updated_at", limit: PAGE_SIZE, offset }) : Promise.resolve(null)),
    [filterKey, view, offset],
  );
  const resolvedRows = resolved.data?.items ?? [];

  const reload = () => {
    void open.reload();
    void metrics.reload();
    void resolved.reload();
  };

  const openColumns: Column<BillSummary>[] = [
    { key: "bill", header: "Invoice", render: (row) => <div><p className="font-semibold">{row.bill_number}</p><p className="text-xs text-slate-500 dark:text-zinc-400">{row.carrier_name}</p></div> },
    { key: "date", header: "Bill date", hideOnMobile: true, render: (row) => formatDate(row.bill_date) },
    { key: "reason", header: "Disputed for", className: "max-w-[260px]", render: (row) => <IssueSummary issues={row.issues} count={row.issue_count} /> },
    { key: "age", header: "Open for", hideOnMobile: true, render: (row) => formatRelative(row.updated_at ?? row.created_at) },
    { key: "amount", header: "Disputed value", align: "right", render: (row) => <span className="font-semibold tabular-nums">{formatCurrency(row.total_amount, true)}</span> },
    {
      key: "action",
      header: "",
      align: "right",
      render: (row) =>
        can("bills:review") ? (
          <Button size="sm" icon={<ShieldCheck className="h-3.5 w-3.5" />} onClick={(event) => { event.stopPropagation(); setResolving(row); }}>Resolve</Button>
        ) : null,
    },
  ];

  const resolvedColumns: Column<BillSummary>[] = [
    { key: "bill", header: "Invoice", render: (row) => <div><p className="font-semibold">{row.bill_number}</p><p className="text-xs text-slate-500 dark:text-zinc-400">{row.carrier_name}</p></div> },
    { key: "status", header: "Outcome", render: (row) => humanize(row.resolution ?? row.status) },
    { key: "billed", header: "Billed", align: "right", render: (row) => <span className="tabular-nums">{formatCurrency(row.total_amount, true)}</span> },
    { key: "paid", header: "Payable", align: "right", render: (row) => <span className="tabular-nums">{formatCurrency(row.status === "rejected" ? 0 : row.approved_amount ?? row.total_amount, true)}</span> },
    { key: "saved", header: "Recovered", align: "right", render: (row) => <span className="font-semibold tabular-nums text-emerald-700 dark:text-emerald-300">{formatCurrency(row.status === "rejected" ? row.total_amount : row.total_amount - (row.approved_amount ?? row.total_amount), true)}</span> },
  ];

  const openValue = (open.data?.items ?? []).reduce((sum, row) => sum + row.total_amount, 0);

  return (
    <>
      <PageHeader
        eyebrow="Audit"
        title="Disputes"
        description="Invoices sent back to carriers. Record the outcome when the carrier issues a credit note, withdraws the invoice or justifies the charge."
        actions={<Button variant="secondary" onClick={reload} icon={<RefreshCw className="h-4 w-4" />}>Refresh</Button>}
      />
      <section className="grid gap-4 sm:grid-cols-3">
        <KpiCard label="Open disputes" value={open.data?.total ?? "—"} icon={<ShieldAlert className="h-4 w-4" />} tone={open.data?.total ? "warn" : "default"} />
        <KpiCard label="Value under dispute" value={formatCompactCurrency(openValue)} detail={open.data && open.data.total > PAGE_SIZE ? "First page only" : undefined} />
        <KpiCard label="Recovered to date" value={formatCompactCurrency(metrics.data?.recovered_value)} tone={(metrics.data?.recovered_value ?? 0) > 0 ? "good" : "default"} />
      </section>
      <Card className="overflow-hidden">
        <div className="border-b border-slate-200 p-4 dark:border-white/10">
          <Segmented options={[{ id: "open", label: "Open", count: open.data?.total }, { id: "resolved", label: "Resolved & recovered", count: resolved.data?.total }]} value={view} onChange={(next) => { setView(next); setOffset(0); }} />
        </div>
        <Toolbar>
          <SearchInput value={q} onChange={setQ} placeholder="Search number, carrier or lane" className="lg:max-w-xs" />
          <FilterSelect label="Carrier" value={carrier} onChange={setCarrier}>
            <option value="">All carriers</option>
            {carriers.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
          </FilterSelect>
          <FilterDate label="Billed from" value={from} onChange={setFrom} />
          <FilterDate label="To" value={to} onChange={setTo} />
          {filtered ? <Button variant="ghost" size="sm" icon={<FilterX className="h-3.5 w-3.5" />} onClick={() => { setQ(""); setCarrier(""); setFrom(""); setTo(""); }}>Clear</Button> : null}
        </Toolbar>
        {canBulk ? <BillBulkActions selected={selection.selected} onClear={selection.clear} onDone={reload} actions={view === "open" ? ["reaudit", "delete"] : ["delete"]} /> : null}
        {view === "open" ? (
          <DataTable
            rows={open.data?.items ?? []}
            columns={openColumns}
            loading={open.loading}
            error={open.error}
            onRetry={open.reload}
            getRowId={(row) => row.id}
            rowHref={(row) => href(`invoices/${encodeURIComponent(row.id)}`)}
            selection={canBulk ? { selected: selection.selected, onChange: selection.setSelected } : undefined}
            pagination={open.data ? { total: open.data.total, limit: PAGE_SIZE, offset, onChange: setOffset } : undefined}
            empty={<EmptyState icon={<ShieldCheck className="h-5 w-5" />} title="No open disputes" description="When a reviewer disputes an invoice it lands here until the carrier responds." />}
          />
        ) : (
          <DataTable
            rows={resolvedRows}
            columns={resolvedColumns}
            loading={resolved.loading}
            error={resolved.error}
            onRetry={resolved.reload}
            getRowId={(row) => row.id}
            rowHref={(row) => href(`invoices/${encodeURIComponent(row.id)}`)}
            selection={canBulk ? { selected: selection.selected, onChange: selection.setSelected } : undefined}
            pagination={resolved.data ? { total: resolved.data.total, limit: PAGE_SIZE, offset, onChange: setOffset } : undefined}
            empty={<EmptyState title="No resolved disputes yet" description="Credit notes and withdrawn invoices appear here with the amount recovered." />}
          />
        )}
      </Card>
      {resolving ? <ResolveDisputeModal bill={resolving} onClose={() => setResolving(null)} onResolved={reload} /> : null}
    </>
  );
}
