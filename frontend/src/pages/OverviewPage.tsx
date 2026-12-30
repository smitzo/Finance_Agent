import { ArrowRight, BadgeIndianRupee, Building2, CheckCircle2, Circle, ClipboardCheck, FileInput, Handshake, PiggyBank, RefreshCw, ShieldAlert, Timer, Truck, Boxes, Wallet } from "lucide-react";
import { useMemo, useRef } from "react";
import { Badge } from "../components/ui/Badge";
import { Button, LinkButton } from "../components/ui/Button";
import { Card, CardBody, CardHeader } from "../components/ui/Card";
import { DataTable, type Column } from "../components/ui/DataTable";
import { KpiCard } from "../components/ui/KpiCard";
import { PageHeader } from "../components/ui/PageHeader";
import { ErrorState, LoadingBlock, Notice } from "../components/ui/States";
import { StatusBadge } from "../components/ui/StatusBadge";
import { useAuth } from "../context/AuthContext";
import { IssueSummary } from "../features/bills/Findings";
import { api } from "../lib/api";
import { formatCompactCurrency, formatCurrency, formatDate, formatHours, formatPercent, humanize } from "../lib/format";
import { href } from "../lib/router";
import { useAsync, usePolling } from "../lib/useAsync";
import type { BillSummary, Metrics } from "../types";

type OverviewData = {
  metrics: Metrics;
  recent: BillSummary[];
  setup: { company: boolean; carriers: number; contracts: number; shipments: number };
};

async function loadSetup(): Promise<OverviewData["setup"]> {
  const [company, carriers, contracts, shipments] = await Promise.all([
    api.company().catch(() => null),
    api.carriers({ limit: 1 }).catch(() => ({ total: 0 })),
    api.contracts({ limit: 1 }).catch(() => ({ total: 0 })),
    api.shipments({ limit: 1 }).catch(() => ({ total: 0 })),
  ]);
  return { company: Boolean(company), carriers: carriers.total, contracts: contracts.total, shipments: shipments.total };
}

/** Live figures every time; the setup checklist only when not already loaded (it cannot change while polling). */
async function loadOverview(setup: OverviewData["setup"] | null): Promise<OverviewData> {
  const [metrics, recent, loadedSetup] = await Promise.all([
    api.metrics(),
    api.bills({ limit: 8, sort: "-created_at" }),
    setup ?? loadSetup(),
  ]);
  return { metrics, recent: recent.items, setup: loadedSetup };
}

function greeting() {
  const hour = new Date().getHours();
  if (hour < 12) return "Good morning";
  if (hour < 17) return "Good afternoon";
  return "Good evening";
}

export function OverviewPage() {
  const { session, can } = useAuth();
  const tenantId = session?.tenantId;
  const setupCache = useRef<{ tenantId?: string; setup: OverviewData["setup"] } | null>(null);
  const { data, error, loading, reload } = useAsync(async () => {
    const entry = setupCache.current;
    const next = await loadOverview(entry && entry.tenantId === tenantId ? entry.setup : null);
    setupCache.current = { tenantId, setup: next.setup };
    return next;
  }, [tenantId]);
  const refresh = () => {
    setupCache.current = null;
    void reload();
  };
  const busy = Boolean(data && ((data.metrics.by_status.pending ?? 0) + (data.metrics.by_status.processing ?? 0) > 0));
  const polling = usePolling(() => void reload(), 5000, busy, 10 * 60_000);

  if (error && !data) return <Card><ErrorState message={error} onRetry={refresh} /></Card>;
  if (!data) return <Card><LoadingBlock rows={8} /></Card>;

  const { metrics, recent, setup } = data;
  const s = metrics.by_status;
  const inFlight = (s.pending ?? 0) + (s.processing ?? 0);
  const name = session?.user.display_name || session?.user.username;
  const setupDone = setup.company && setup.carriers > 0 && setup.contracts > 0 && setup.shipments > 0 && metrics.total_bills > 0;

  return (
    <>
      <PageHeader
        eyebrow={new Date().toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long" })}
        title={`${greeting()}, ${name}`}
        description={
          inFlight
            ? polling.stalled
              ? `${inFlight} invoice${inFlight === 1 ? " is" : "s are"} still queued. Refresh to check again.`
              : `${inFlight} invoice${inFlight === 1 ? " is" : "s are"} being audited right now. This page refreshes automatically.`
            : metrics.review_backlog
              ? `${metrics.review_backlog} invoice${metrics.review_backlog === 1 ? " needs" : "s need"} a reviewer decision.`
              : "Nothing is waiting on you. New invoices are audited as they arrive."
        }
        actions={
          <>
            <Button variant="secondary" onClick={refresh} icon={<RefreshCw className={`h-4 w-4 ${loading ? "animate-spin motion-reduce:animate-none" : ""}`} />}>Refresh</Button>
            {can("bills:write") ? <LinkButton href={href("intake")} icon={<FileInput className="h-4 w-4" />}>Add invoices</LinkButton> : null}
          </>
        }
      />
      {polling.stalled ? (
        <Notice tone="warning" action={<Button size="sm" variant="secondary" onClick={polling.resume}>Check again</Button>}>
          Some invoices are still queued after 10 minutes. The audit worker may be starting or busy.
        </Notice>
      ) : null}

      {!setupDone ? <SetupChecklist setup={setup} bills={metrics.total_bills} /> : null}

      <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard label="Billed by carriers" value={formatCompactCurrency(metrics.billed_value)} detail={`${metrics.total_bills.toLocaleString("en-IN")} invoices`} icon={<Wallet className="h-4 w-4" />} href={href("invoices")} />
        <KpiCard label="Approved for payment" value={formatCompactCurrency(metrics.approved_value)} detail={`${s.approved ?? 0} invoices · auto-approval ${formatPercent(metrics.auto_approval_rate)}`} icon={<CheckCircle2 className="h-4 w-4" />} tone="good" href={href("approved")} />
        <KpiCard label="Held for review or dispute" value={formatCompactCurrency(metrics.held_value)} detail={`${metrics.review_backlog} in review · ${s.disputed ?? 0} disputed`} icon={<ShieldAlert className="h-4 w-4" />} tone={metrics.held_value ? "warn" : "default"} href={href("exceptions")} />
        <KpiCard label="Recovered" value={formatCompactCurrency(metrics.recovered_value)} detail="Rejected, withdrawn and credit-noted amounts" icon={<PiggyBank className="h-4 w-4" />} tone={(metrics.recovered_value ?? 0) > 0 ? "good" : "default"} href={href("disputes")} />
      </section>

      <section className="grid gap-6 xl:grid-cols-[1fr_360px]">
        <Card>
          <CardHeader title="Invoice intake, last 30 days" description="Daily invoices received; amber shows those held for a person." />
          <CardBody>
            <DailyChart daily={metrics.daily} />
          </CardBody>
        </Card>
        <div className="grid content-start gap-4">
          <a href={href("exceptions")} className="group rounded-2xl border border-amber-200 bg-amber-50 p-4 transition hover:border-amber-300 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-500 dark:border-amber-400/20 dark:bg-amber-400/[0.06]">
            <div className="flex items-center justify-between">
              <span className="flex items-center gap-2 text-sm font-semibold text-amber-900 dark:text-amber-100"><ClipboardCheck className="h-4 w-4" /> Exceptions queue</span>
              <ArrowRight className="h-4 w-4 text-amber-700 transition group-hover:translate-x-0.5 motion-reduce:transform-none" />
            </div>
            <p className="mt-3 text-3xl font-semibold tabular-nums text-amber-950 dark:text-amber-50">{metrics.review_backlog + (s.failed ?? 0)}</p>
            <p className="mt-1 text-xs text-amber-800/80 dark:text-amber-200/70">
              Oldest waiting {formatHours(metrics.oldest_review_age_hours)}{s.failed ? ` · ${s.failed} failed audits` : ""}
            </p>
          </a>
          <Card>
            <CardHeader title="Top exception reasons" />
            <CardBody className="grid gap-3">
              {metrics.top_exceptions.length ? (
                metrics.top_exceptions.slice(0, 6).map((item) => {
                  const max = metrics.top_exceptions[0]?.count || 1;
                  return (
                    <div key={item.code}>
                      <div className="flex justify-between text-xs"><span className="font-medium">{humanize(item.code)}</span><span className="tabular-nums text-slate-500">{item.count}</span></div>
                      <div className="mt-1.5 h-1.5 rounded-full bg-slate-100 dark:bg-white/10"><div className="h-full rounded-full bg-amber-500" style={{ width: `${(item.count / max) * 100}%` }} /></div>
                    </div>
                  );
                })
              ) : (
                <p className="text-sm text-slate-500 dark:text-zinc-400">No exceptions recorded yet.</p>
              )}
            </CardBody>
          </Card>
          <div className="grid grid-cols-2 gap-4">
            <KpiCard label="Avg. audit time" value={metrics.avg_processing_seconds != null ? `${metrics.avg_processing_seconds.toFixed(1)}s` : "—"} icon={<Timer className="h-4 w-4" />} />
            <KpiCard label="Avg. confidence" value={formatPercent(metrics.avg_confidence_score)} icon={<BadgeIndianRupee className="h-4 w-4" />} />
          </div>
        </div>
      </section>

      <section className="grid gap-6 xl:grid-cols-[1.4fr_1fr]">
        <Card className="overflow-hidden">
          <CardHeader title="Latest invoices" actions={<a href={href("invoices")} className="text-xs font-semibold text-emerald-700 hover:underline dark:text-accent">View all</a>} />
          <RecentTable rows={recent} />
        </Card>
        <Card className="overflow-hidden">
          <CardHeader title="Carriers by billed value" description="Held = invoices in review or dispute." actions={<a href={href("carriers")} className="text-xs font-semibold text-emerald-700 hover:underline dark:text-accent">Manage</a>} />
          <DataTable
            minWidth={360}
            dense
            rows={metrics.carriers.slice(0, 8)}
            getRowId={(row) => row.carrier_id ?? row.carrier_name}
            columns={[
              { key: "name", header: "Carrier", render: (row) => <span className="font-medium">{row.carrier_name}</span> },
              { key: "bills", header: "Bills", align: "right", render: (row) => <span className="tabular-nums">{row.bills}</span> },
              { key: "value", header: "Billed", align: "right", render: (row) => <span className="tabular-nums">{formatCompactCurrency(row.billed_value)}</span> },
              { key: "held", header: "Held", align: "right", render: (row) => (row.held ? <Badge tone="warn">{row.held}</Badge> : <span className="text-slate-400">0</span>) },
            ]}
            empty={<p className="p-5 text-sm text-slate-500">No carrier activity yet.</p>}
          />
        </Card>
      </section>
    </>
  );
}

function RecentTable({ rows }: { rows: BillSummary[] }) {
  const columns: Column<BillSummary>[] = [
    { key: "bill", header: "Invoice", render: (row) => <div><p className="font-semibold">{row.bill_number}</p><p className="text-xs text-slate-500 dark:text-zinc-400">{row.carrier_name}</p></div> },
    { key: "date", header: "Date", hideOnMobile: true, render: (row) => formatDate(row.bill_date) },
    { key: "issue", header: "Top finding", hideOnMobile: true, className: "max-w-[200px]", render: (row) => <IssueSummary issues={row.issues} count={row.issue_count} /> },
    { key: "amount", header: "Amount", align: "right", render: (row) => <span className="font-semibold tabular-nums">{formatCurrency(row.total_amount)}</span> },
    { key: "status", header: "Status", render: (row) => <StatusBadge status={row.status} /> },
  ];
  return <DataTable minWidth={520} dense columns={columns} rows={rows} getRowId={(row) => row.id} rowHref={(row) => href(`invoices/${encodeURIComponent(row.id)}`)} empty={<p className="p-5 text-sm text-slate-500">No invoices yet.</p>} />;
}

function DailyChart({ daily }: { daily: Metrics["daily"] }) {
  const days = useMemo(() => {
    const byDate = new Map(daily.map((item) => [item.date, item]));
    const result: Array<{ date: string; bills: number; held: number; billed_value: number }> = [];
    const today = new Date();
    for (let offset = 29; offset >= 0; offset -= 1) {
      const date = new Date(today.getFullYear(), today.getMonth(), today.getDate() - offset);
      const key = `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
      const entry = byDate.get(key);
      result.push({ date: key, bills: entry?.bills ?? 0, held: entry?.held ?? 0, billed_value: entry?.billed_value ?? 0 });
    }
    return result;
  }, [daily]);
  const max = Math.max(1, ...days.map((day) => day.bills));
  const total = days.reduce((sum, day) => sum + day.bills, 0);
  if (!total) return <p className="grid h-48 place-items-center text-sm text-slate-500 dark:text-zinc-400">No invoices received in the last 30 days.</p>;
  return (
    <div>
      <div className="flex h-48 items-end gap-[3px]" role="img" aria-label={`${total} invoices received over the last 30 days`}>
        {days.map((day) => (
          <div key={day.date} className="group relative flex h-full flex-1 flex-col justify-end" title={`${formatDate(day.date)}: ${day.bills} invoices, ${day.held} held, ${formatCurrency(day.billed_value)}`}>
            <div className="flex flex-col justify-end overflow-hidden rounded-t-[3px]" style={{ height: `${(day.bills / max) * 100}%` }}>
              <div className="bg-amber-400 dark:bg-amber-400/80" style={{ height: `${day.bills ? (day.held / day.bills) * 100 : 0}%` }} />
              <div className="flex-1 bg-forest-800 group-hover:bg-emerald-600 dark:bg-accent/70 dark:group-hover:bg-accent" />
            </div>
          </div>
        ))}
      </div>
      <div className="mt-2 flex justify-between text-[11px] text-slate-400">
        <span>{formatDate(days[0].date)}</span>
        <span>Today</span>
      </div>
    </div>
  );
}

function SetupChecklist({ setup, bills }: { setup: OverviewData["setup"]; bills: number }) {
  const { can } = useAuth();
  const steps = [
    { done: setup.company, label: "Company profile", text: "Legal name, GSTIN and billing email.", link: href("settings"), icon: Building2 },
    { done: setup.carriers > 0, label: "Add carriers", text: "The transporters who invoice you.", link: href("carriers"), icon: Truck },
    { done: setup.contracts > 0, label: "Add contracts", text: "Rate cards by lane, fuel and GST terms.", link: href("contracts"), icon: Handshake },
    { done: setup.shipments > 0, label: "Record shipments", text: "Consignments with their delivered BOL weights.", link: href("shipments"), icon: Boxes },
    { done: bills > 0, label: "Ingest invoices", text: "Enter one or import a CSV batch.", link: href("intake"), icon: FileInput },
  ];
  const done = steps.filter((step) => step.done).length;
  return (
    <Card className="overflow-hidden">
      <CardHeader title="Set up your workspace" description={`${done} of ${steps.length} steps complete. Audits are only as good as the contracts and shipments behind them.`}>
        <div className="h-2 w-40 overflow-hidden rounded-full bg-slate-100 dark:bg-white/10"><div className="h-full rounded-full bg-emerald-500" style={{ width: `${(done / steps.length) * 100}%` }} /></div>
      </CardHeader>
      <div className="grid gap-px bg-slate-200 dark:bg-white/10 sm:grid-cols-2 lg:grid-cols-5">
        {steps.map((step) => {
          const Icon = step.icon;
          return (
            <a key={step.label} href={step.link} className="flex gap-3 bg-white p-4 transition hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-emerald-500 dark:bg-forest-950 dark:hover:bg-white/[0.04]">
              {step.done ? <CheckCircle2 className="h-5 w-5 shrink-0 text-emerald-600" /> : <Circle className="h-5 w-5 shrink-0 text-slate-300" />}
              <span>
                <span className="flex items-center gap-1.5 text-sm font-semibold"><Icon className="h-3.5 w-3.5 text-slate-400" />{step.label}</span>
                <span className="mt-0.5 block text-xs text-slate-500 dark:text-zinc-400">{step.text}</span>
              </span>
            </a>
          );
        })}
      </div>
      {!can("records:write") ? <p className="px-5 py-3 text-xs text-slate-500">Ask a manager or workspace admin to complete the remaining steps.</p> : null}
    </Card>
  );
}
