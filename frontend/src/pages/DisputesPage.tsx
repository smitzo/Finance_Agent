import { RefreshCw, ShieldAlert, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { DataTable, type Column } from "../components/ui/DataTable";
import { KpiCard } from "../components/ui/KpiCard";
import { PageHeader } from "../components/ui/PageHeader";
import { EmptyState } from "../components/ui/States";
import { Segmented } from "../components/ui/Tabs";
import { useAuth } from "../context/AuthContext";
import { IssueSummary } from "../features/bills/Findings";
import { ResolveDisputeModal } from "../features/bills/ResolveDisputeModal";
import { api } from "../lib/api";
import { formatCompactCurrency, formatCurrency, formatDate, formatRelative, humanize } from "../lib/format";
import { href } from "../lib/router";
import { useAsync } from "../lib/useAsync";
import type { BillSummary } from "../types";

const PAGE_SIZE = 50;

export function DisputesPage() {
  const { can } = useAuth();
  const [view, setView] = useState<"open" | "resolved">("open");
  const [offset, setOffset] = useState(0);
  const [resolving, setResolving] = useState<BillSummary | null>(null);
  const open = useAsync(() => api.bills({ status: ["disputed"], sort: "created_at", limit: PAGE_SIZE, offset: view === "open" ? offset : 0 }), [view, offset]);
  const metrics = useAsync(() => api.metrics(), []);
  // Resolved disputes are approved or rejected bills with a recorded resolution (latest 500).
  const resolved = useAsync(
    () => (view === "resolved" ? api.bills({ status: ["approved", "rejected"], sort: "-updated_at", limit: 500 }) : Promise.resolve(null)),
    [view],
  );
  const resolvedRows = (resolved.data?.items ?? []).filter((row) => Boolean(row.resolution));

  const reload = () => {
    void open.reload();
    void metrics.reload();
    void resolved.reload();
  };

  const openColumns: Column<BillSummary>[] = [
    { key: "bill", header: "Invoice", render: (row) => <div><p className="font-semibold">{row.bill_number}</p><p className="text-xs text-slate-500 dark:text-zinc-400">{row.carrier_name}</p></div> },
    { key: "date", header: "Bill date", hideOnMobile: true, render: (row) => formatDate(row.bill_date) },
    { key: "reason", header: "Disputed for", className: "max-w-[260px]", render: (row) => <IssueSummary issues={row.issues} /> },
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
        eyebrow="Workspace"
        title="Disputes"
        description="Invoices sent back to carriers. Record the outcome when the carrier issues a credit note, withdraws the invoice or justifies the charge."
        actions={<Button variant="secondary" onClick={reload} icon={<RefreshCw className="h-4 w-4" />}>Refresh</Button>}
      />
      <section className="grid gap-4 sm:grid-cols-3">
        <KpiCard label="Open disputes" value={open.data?.total ?? "—"} icon={<ShieldAlert className="h-4 w-4" />} tone={open.data?.total ? "warn" : "default"} />
        <KpiCard label="Value under dispute" value={formatCompactCurrency(openValue)} detail={open.data && open.data.total > PAGE_SIZE ? "First page only" : undefined} />
        <KpiCard label="Recovered to date" value={formatCompactCurrency(metrics.data?.recovered_value)} tone="dark" />
      </section>
      <Card className="overflow-hidden">
        <div className="border-b border-slate-200 p-4 dark:border-white/10">
          <Segmented options={[{ id: "open", label: "Open", count: open.data?.total }, { id: "resolved", label: "Resolved & recovered" }]} value={view} onChange={(next) => { setView(next); setOffset(0); }} />
        </div>
        {view === "open" ? (
          <DataTable
            rows={open.data?.items ?? []}
            columns={openColumns}
            loading={open.loading}
            error={open.error}
            onRetry={open.reload}
            getRowId={(row) => row.id}
            rowHref={(row) => href(`invoices/${encodeURIComponent(row.id)}`)}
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
            empty={<EmptyState title="No resolved disputes yet" description="Credit notes and withdrawn invoices appear here with the amount recovered." />}
          />
        )}
      </Card>
      {resolving ? <ResolveDisputeModal bill={resolving} onClose={() => setResolving(null)} onResolved={reload} /> : null}
    </>
  );
}
