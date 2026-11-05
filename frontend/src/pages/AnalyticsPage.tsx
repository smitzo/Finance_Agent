import { Download, RefreshCw } from "lucide-react";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card, CardBody, CardHeader } from "../components/ui/Card";
import { DataTable } from "../components/ui/DataTable";
import { KpiCard } from "../components/ui/KpiCard";
import { PageHeader } from "../components/ui/PageHeader";
import { ErrorState, LoadingBlock } from "../components/ui/States";
import { statusLabel } from "../components/ui/StatusBadge";
import { api } from "../lib/api";
import { downloadText, toCsv } from "../lib/csv";
import { formatCompactCurrency, formatCurrency, formatHours, formatPercent, humanize, todayIso } from "../lib/format";
import { href } from "../lib/router";
import { useAsync } from "../lib/useAsync";
import type { Metrics } from "../types";

const statusColors: Record<string, string> = {
  approved: "bg-emerald-500",
  awaiting_review: "bg-amber-400",
  disputed: "bg-orange-500",
  rejected: "bg-rose-500",
  failed: "bg-rose-800",
  pending: "bg-sky-400",
  processing: "bg-sky-600",
};

export function AnalyticsPage() {
  const { data, error, loading, reload } = useAsync(() => api.metrics(), []);
  if (error && !data) return <Card><ErrorState message={error} onRetry={reload} /></Card>;
  if (!data) return <Card><LoadingBlock rows={10} /></Card>;
  const metrics = data;
  const recoveryRate = metrics.billed_value ? metrics.recovered_value / metrics.billed_value : null;

  function exportCarriers() {
    downloadText(
      `carrier-scorecard-${todayIso()}.csv`,
      toCsv(["carrier_id", "carrier_name", "bills", "billed_value", "held", "exception_rate"], metrics.carriers.map((row) => [row.carrier_id, row.carrier_name, row.bills, row.billed_value, row.held, row.bills ? (row.held / row.bills).toFixed(3) : 0])),
    );
  }

  return (
    <>
      <PageHeader
        eyebrow="Insights"
        title="Analytics"
        description="Where carrier billing goes wrong, how fast the team clears exceptions, and how much the audit recovers."
        actions={
          <>
            <Button variant="secondary" onClick={reload} icon={<RefreshCw className={`h-4 w-4 ${loading ? "animate-spin motion-reduce:animate-none" : ""}`} />}>Refresh</Button>
            <Button variant="secondary" onClick={exportCarriers} disabled={!metrics.carriers.length} icon={<Download className="h-4 w-4" />}>Carrier scorecard</Button>
          </>
        }
      />
      <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard label="Recovery rate" value={formatPercent(recoveryRate, 1)} detail={`${formatCompactCurrency(metrics.recovered_value)} of ${formatCompactCurrency(metrics.billed_value)} billed`} tone="dark" />
        <KpiCard label="Auto-approval rate" value={formatPercent(metrics.auto_approval_rate)} detail="Completed audits needing no person" tone="good" />
        <KpiCard label="Review backlog" value={metrics.review_backlog} detail={`Oldest ${formatHours(metrics.oldest_review_age_hours)}`} tone={metrics.review_backlog ? "warn" : "default"} href={href("exceptions")} />
        <KpiCard label="Average audit time" value={metrics.avg_processing_seconds != null ? `${metrics.avg_processing_seconds.toFixed(1)}s` : "—"} detail={`Confidence ${formatPercent(metrics.avg_confidence_score)}`} />
      </section>

      <section className="grid gap-6 xl:grid-cols-2">
        <Card>
          <CardHeader title="Invoice outcomes" description={`${metrics.total_bills.toLocaleString("en-IN")} invoices in total.`} />
          <CardBody>
            <StatusBreakdown metrics={metrics} />
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="Value flow" description="Where billed money ends up." />
          <CardBody className="grid gap-4">
            {[
              { label: "Approved for payment", value: metrics.approved_value, color: "bg-emerald-500" },
              { label: "Held in review or dispute", value: metrics.held_value, color: "bg-amber-400" },
              { label: "Recovered", value: metrics.recovered_value, color: "bg-[#173b33] dark:bg-[#d8ff5f]" },
            ].map((item) => (
              <div key={item.label}>
                <div className="flex justify-between text-sm"><span>{item.label}</span><span className="font-semibold tabular-nums">{formatCurrency(item.value)}</span></div>
                <div className="mt-1.5 h-2 rounded-full bg-slate-100 dark:bg-white/10"><div className={`h-full rounded-full ${item.color}`} style={{ width: `${metrics.billed_value ? Math.min(100, (item.value / metrics.billed_value) * 100) : 0}%` }} /></div>
              </div>
            ))}
          </CardBody>
        </Card>
      </section>

      <section className="grid gap-6 xl:grid-cols-[1fr_1.3fr]">
        <Card className="overflow-hidden">
          <CardHeader title="Exception reasons" description="Most frequent audit findings across all invoices." />
          <DataTable
            minWidth={320}
            dense
            rows={metrics.top_exceptions}
            getRowId={(row) => row.code}
            columns={[
              { key: "code", header: "Finding", render: (row) => <span className="font-medium">{humanize(row.code)}</span> },
              { key: "count", header: "Invoices", align: "right", render: (row) => <span className="tabular-nums">{row.count}</span> },
              { key: "share", header: "Share", align: "right", render: (row) => <span className="tabular-nums text-slate-500">{formatPercent(metrics.total_bills ? row.count / metrics.total_bills : null)}</span> },
            ]}
            empty={<p className="p-5 text-sm text-slate-500">No exceptions recorded.</p>}
          />
        </Card>
        <Card className="overflow-hidden">
          <CardHeader title="Carrier scorecard" description="Exception rate = share of a carrier's invoices held for a person." />
          <DataTable
            minWidth={480}
            dense
            rows={metrics.carriers}
            getRowId={(row) => row.carrier_id ?? row.carrier_name}
            rowHref={(row) => (row.carrier_id ? href("invoices", { carrier: row.carrier_id }) : undefined)}
            columns={[
              { key: "name", header: "Carrier", render: (row) => <span className="font-medium">{row.carrier_name}</span> },
              { key: "bills", header: "Invoices", align: "right", render: (row) => <span className="tabular-nums">{row.bills}</span> },
              { key: "value", header: "Billed", align: "right", render: (row) => <span className="tabular-nums">{formatCompactCurrency(row.billed_value)}</span> },
              {
                key: "rate",
                header: "Exception rate",
                align: "right",
                render: (row) => {
                  const rate = row.bills ? row.held / row.bills : 0;
                  return <Badge tone={rate > 0.3 ? "danger" : rate > 0.1 ? "warn" : "good"}>{formatPercent(rate)}</Badge>;
                },
              },
            ]}
            empty={<p className="p-5 text-sm text-slate-500">No carrier activity yet.</p>}
          />
        </Card>
      </section>
    </>
  );
}

function StatusBreakdown({ metrics }: { metrics: Metrics }) {
  const entries = Object.entries(metrics.by_status).filter(([, count]) => count > 0).sort((a, b) => b[1] - a[1]);
  const total = entries.reduce((sum, [, count]) => sum + count, 0);
  if (!total) return <p className="text-sm text-slate-500">No invoices yet.</p>;
  return (
    <div className="grid gap-5">
      <div className="flex h-3 overflow-hidden rounded-full" role="img" aria-label="Invoice status distribution">
        {entries.map(([status, count]) => <div key={status} className={statusColors[status] ?? "bg-slate-400"} style={{ width: `${(count / total) * 100}%` }} title={`${statusLabel(status)}: ${count}`} />)}
      </div>
      <div className="grid gap-2 sm:grid-cols-2">
        {entries.map(([status, count]) => (
          <a key={status} href={href("invoices", { status })} className="flex items-center justify-between rounded-lg px-2 py-1.5 text-sm hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 dark:hover:bg-white/5">
            <span className="flex items-center gap-2"><span className={`h-2.5 w-2.5 rounded-full ${statusColors[status] ?? "bg-slate-400"}`} />{statusLabel(status)}</span>
            <span className="tabular-nums text-slate-500">{count} · {formatPercent(count / total)}</span>
          </a>
        ))}
      </div>
    </div>
  );
}
