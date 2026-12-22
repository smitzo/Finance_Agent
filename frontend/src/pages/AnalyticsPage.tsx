import { CalendarRange, Download, FilterX, RefreshCw } from "lucide-react";
import { useState } from "react";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card, CardBody, CardHeader } from "../components/ui/Card";
import { DataTable } from "../components/ui/DataTable";
import { KpiCard } from "../components/ui/KpiCard";
import { PageHeader } from "../components/ui/PageHeader";
import { ErrorState, LoadingBlock } from "../components/ui/States";
import { statusLabel } from "../components/ui/StatusBadge";
import { FilterDate, FilterSelect, Toolbar } from "../components/ui/Toolbar";
import { BarList, ColumnChart } from "../features/analytics/Charts";
import { api } from "../lib/api";
import { downloadText, toCsv } from "../lib/csv";
import { formatCompactCurrency, formatCurrency, formatPercent, humanize, todayIso } from "../lib/format";
import { href } from "../lib/router";
import { useAsync } from "../lib/useAsync";
import { useCarrierOptions } from "../lib/useCarriers";
import type { Metrics } from "../types";

// Status colors are reserved for invoice state and always paired with a label.
const statusColors: Record<string, string> = {
  approved: "bg-emerald-500",
  awaiting_review: "bg-amber-400",
  disputed: "bg-orange-500",
  rejected: "bg-rose-500",
  failed: "bg-rose-800",
  pending: "bg-sky-400",
  processing: "bg-sky-600",
};

type Period = "all" | "this_year" | "last_year" | "last_90" | "custom";

function periodRange(period: Period, from: string, to: string): { date_from?: string; date_to?: string } {
  const today = new Date();
  const year = today.getFullYear();
  switch (period) {
    case "this_year":
      return { date_from: `${year}-01-01`, date_to: todayIso() };
    case "last_year":
      return { date_from: `${year - 1}-01-01`, date_to: `${year - 1}-12-31` };
    case "last_90": {
      const start = new Date(today.getTime() - 89 * 86_400_000);
      return { date_from: start.toISOString().slice(0, 10), date_to: todayIso() };
    }
    case "custom":
      return { date_from: from || undefined, date_to: to || undefined };
    default:
      return {};
  }
}

const monthFormat = new Intl.DateTimeFormat("en-IN", { month: "short", year: "2-digit" });
const monthLabel = (month: string) => monthFormat.format(new Date(`${month}-01T00:00:00`));

export function AnalyticsPage() {
  const [period, setPeriod] = useState<Period>("all");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [carrier, setCarrier] = useState("");
  const carriers = useCarrierOptions();
  const range = periodRange(period, from, to);
  const query = { ...range, carrier_id: carrier || undefined };
  const { data, error, loading, reload } = useAsync(() => api.metrics(query), [period, from, to, carrier]);
  const filtered = period !== "all" || Boolean(carrier);

  const filters = (
    <Card className="overflow-hidden">
      <Toolbar>
        <span className="flex items-center gap-2 text-sm font-semibold"><CalendarRange className="h-4 w-4 text-emerald-600 dark:text-accent" /> Bill date</span>
        <FilterSelect label="Period" value={period} onChange={(value) => setPeriod(value as Period)}>
          <option value="all">All time</option>
          <option value="this_year">This year</option>
          <option value="last_year">Last year</option>
          <option value="last_90">Last 90 days</option>
          <option value="custom">Custom range</option>
        </FilterSelect>
        {period === "custom" ? (
          <>
            <FilterDate label="From" value={from} onChange={setFrom} />
            <FilterDate label="To" value={to} onChange={setTo} />
          </>
        ) : null}
        <FilterSelect label="Carrier" value={carrier} onChange={setCarrier}>
          <option value="">All carriers</option>
          {carriers.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
        </FilterSelect>
        {filtered ? <Button variant="ghost" size="sm" icon={<FilterX className="h-3.5 w-3.5" />} onClick={() => { setPeriod("all"); setFrom(""); setTo(""); setCarrier(""); }}>Clear</Button> : null}
      </Toolbar>
    </Card>
  );

  const header = (metrics: Metrics | null) => (
    <PageHeader
      eyebrow="Insights"
      title="Analytics"
      description="Where carrier billing goes wrong, how fast the team clears exceptions, and how much the audit recovers."
      actions={
        <>
          <Button variant="secondary" onClick={reload} icon={<RefreshCw className={`h-4 w-4 ${loading ? "animate-spin motion-reduce:animate-none" : ""}`} />}>Refresh</Button>
          <Button variant="secondary" onClick={() => metrics && exportReport(metrics)} disabled={!metrics?.total_bills} icon={<Download className="h-4 w-4" />}>Export report</Button>
        </>
      }
    />
  );

  if (error && !data) return <>{header(null)}{filters}<Card><ErrorState message={error} onRetry={reload} /></Card></>;
  if (!data) return <>{header(null)}{filters}<Card><LoadingBlock rows={10} /></Card></>;
  const metrics = data;
  const recoveryRate = metrics.billed_value ? metrics.recovered_value / metrics.billed_value : null;
  const heldCount = (metrics.by_status.awaiting_review ?? 0) + (metrics.by_status.disputed ?? 0) + (metrics.by_status.failed ?? 0);

  return (
    <>
      {header(metrics)}
      {filters}
      <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard label="Billed" value={formatCompactCurrency(metrics.billed_value)} detail={`${metrics.total_bills.toLocaleString("en-IN")} invoices`} />
        <KpiCard label="Recovered" value={formatCompactCurrency(metrics.recovered_value)} detail={`${formatPercent(recoveryRate, 1)} of billed, via disputes`} tone={(metrics.recovered_value ?? 0) > 0 ? "good" : "default"} />
        <KpiCard label="Auto-approval rate" value={formatPercent(metrics.auto_approval_rate)} detail="Completed audits needing no person" tone="good" />
        <KpiCard
          label="Open exceptions"
          value={heldCount.toLocaleString("en-IN")}
          detail={heldCount ? `${metrics.by_status.awaiting_review ?? 0} in review · ${metrics.by_status.disputed ?? 0} in dispute${metrics.by_status.failed ? ` · ${metrics.by_status.failed} failed` : ""}` : "Nothing waiting on your team"}
          tone={heldCount ? "warn" : "default"}
          href={href("exceptions")}
        />
      </section>

      <section className="grid gap-6 xl:grid-cols-[1.6fr_1fr]">
        <Card>
          <CardHeader title="Billed value by month" description="Invoice totals by bill date. Hover a month for counts, approvals and holds." />
          <CardBody>
            {metrics.monthly.length ? (
              <ColumnChart
                ariaLabel="Billed value by month"
                formatValue={formatCompactCurrency}
                data={metrics.monthly.map((row) => ({
                  key: row.month,
                  label: monthLabel(row.month),
                  value: row.billed_value,
                  tooltip: (
                    <>
                      <p className="font-semibold">{monthLabel(row.month)}</p>
                      <dl className="mt-2 grid grid-cols-[1fr_auto] gap-x-4 gap-y-1 text-slate-600 dark:text-zinc-300">
                        <dt>Billed</dt><dd className="text-right font-semibold tabular-nums text-slate-900 dark:text-white">{formatCurrency(row.billed_value)}</dd>
                        <dt>Invoices</dt><dd className="text-right tabular-nums">{row.bills}</dd>
                        <dt>Approved</dt><dd className="text-right tabular-nums">{formatCurrency(row.approved_value)}</dd>
                        <dt>Held</dt><dd className="text-right tabular-nums">{row.held}</dd>
                        <dt>Recovered</dt><dd className="text-right tabular-nums">{formatCurrency(row.recovered_value)}</dd>
                      </dl>
                    </>
                  ),
                }))}
              />
            ) : (
              <p className="py-16 text-center text-sm text-slate-500">No invoices in this period.</p>
            )}
            {metrics.monthly.length ? (
              <details className="mt-4 text-sm">
                <summary className="cursor-pointer text-xs font-semibold text-emerald-700 dark:text-accent">Show as table</summary>
                <div className="mt-3 overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="text-slate-500"><tr><th className="py-1.5">Month</th><th className="text-right">Invoices</th><th className="text-right">Billed</th><th className="text-right">Approved</th><th className="text-right">Held</th><th className="text-right">Recovered</th></tr></thead>
                    <tbody>
                      {metrics.monthly.map((row) => (
                        <tr key={row.month} className="border-t border-slate-100 tabular-nums dark:border-white/5">
                          <td className="py-1.5">{monthLabel(row.month)}</td><td className="text-right">{row.bills}</td><td className="text-right">{formatCurrency(row.billed_value)}</td>
                          <td className="text-right">{formatCurrency(row.approved_value)}</td><td className="text-right">{row.held}</td><td className="text-right">{formatCurrency(row.recovered_value)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </details>
            ) : null}
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="Where the money goes" description="Share of billed value by outcome." />
          <CardBody className="grid gap-5">
            {[
              { label: "Approved for payment", value: metrics.approved_value, color: "bg-emerald-500" },
              { label: "Held in review or dispute", value: metrics.held_value, color: "bg-amber-400" },
              { label: "Recovered through disputes", value: metrics.recovered_value, color: "bg-forest-800 dark:bg-accent" },
              { label: "Rejected at review", value: metrics.rejected_value ?? 0, color: "bg-rose-500" },
            ].map((item) => (
              <div key={item.label}>
                <div className="flex justify-between gap-3 text-sm"><span>{item.label}</span><span className="font-semibold tabular-nums">{formatCurrency(item.value)}</span></div>
                <div className="mt-1.5 h-2 rounded-full bg-slate-100 dark:bg-white/10"><div className={`h-full rounded-full ${item.color}`} style={{ width: `${metrics.billed_value ? Math.min(100, (item.value / metrics.billed_value) * 100) : 0}%` }} /></div>
                <p className="mt-1 text-xs text-slate-500 dark:text-zinc-400">{formatPercent(metrics.billed_value ? item.value / metrics.billed_value : null, 1)} of billed</p>
              </div>
            ))}
          </CardBody>
        </Card>
      </section>

      <section className="grid gap-6 xl:grid-cols-2">
        <Card>
          <CardHeader title="Invoice outcomes" description={`${metrics.total_bills.toLocaleString("en-IN")} invoices. Select a status to open them.`} />
          <CardBody><StatusBreakdown metrics={metrics} /></CardBody>
        </Card>
        <Card>
          <CardHeader title="Why invoices are held" description="Most frequent audit findings, by invoices affected." />
          <CardBody>
            <BarList
              empty={<p className="text-sm text-slate-500">No exceptions in this period.</p>}
              data={metrics.top_exceptions.map((row) => ({
                key: row.code,
                label: humanize(row.code),
                value: row.count,
                display: `${row.count} · ${formatPercent(metrics.total_bills ? row.count / metrics.total_bills : null)}`,
              }))}
            />
          </CardBody>
        </Card>
      </section>

      <section className="grid gap-6 xl:grid-cols-[1.4fr_1fr]">
        <Card className="overflow-hidden">
          <CardHeader title="Carrier scorecard" description="Exception rate is the share of a carrier's invoices held for a person." />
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
            empty={<p className="p-5 text-sm text-slate-500">No carrier activity in this period.</p>}
          />
        </Card>
        <Card>
          <CardHeader title="Top lanes" description="Billed value by lane, with invoices held." />
          <CardBody>
            <BarList
              empty={<p className="text-sm text-slate-500">No lanes in this period.</p>}
              data={metrics.lanes.map((row) => ({
                key: row.lane ?? "none",
                label: row.lane ?? "No lane",
                value: row.billed_value,
                display: formatCompactCurrency(row.billed_value),
                detail: `${row.bills} invoices${row.held ? ` · ${row.held} held` : ""}`,
              }))}
            />
          </CardBody>
        </Card>
      </section>
    </>
  );
}

function exportReport(metrics: Metrics) {
  const rows: unknown[][] = [
    ["summary", "billed_value", "", metrics.billed_value],
    ["summary", "approved_value", "", metrics.approved_value],
    ["summary", "held_value", "", metrics.held_value],
    ["summary", "recovered_value", "", metrics.recovered_value],
    ["summary", "invoices", "", metrics.total_bills],
    ...metrics.monthly.map((row) => ["month", row.month, row.bills, row.billed_value]),
    ...metrics.carriers.map((row) => ["carrier", row.carrier_name, row.bills, row.billed_value]),
    ...metrics.lanes.map((row) => ["lane", row.lane ?? "", row.bills, row.billed_value]),
    ...metrics.top_exceptions.map((row) => ["finding", row.code, row.count, ""]),
  ];
  const period = [metrics.filters?.date_from, metrics.filters?.date_to].filter(Boolean).join("_to_") || "all-time";
  downloadText(`freightflow-analytics-${period}-${todayIso()}.csv`, toCsv(["section", "name", "invoices", "value"], rows));
}

function StatusBreakdown({ metrics }: { metrics: Metrics }) {
  const entries = Object.entries(metrics.by_status).filter(([, count]) => count > 0).sort((a, b) => b[1] - a[1]);
  const total = entries.reduce((sum, [, count]) => sum + count, 0);
  if (!total) return <p className="text-sm text-slate-500">No invoices in this period.</p>;
  return (
    <div className="grid gap-5">
      <div className="flex h-3 gap-[2px] overflow-hidden rounded-full" role="img" aria-label="Invoice status distribution">
        {entries.map(([status, count]) => <div key={status} className={statusColors[status] ?? "bg-slate-400"} style={{ width: `${(count / total) * 100}%` }} title={`${statusLabel(status)}: ${count}`} />)}
      </div>
      <div className="grid gap-1 sm:grid-cols-2">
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
