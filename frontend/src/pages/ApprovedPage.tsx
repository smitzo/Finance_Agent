import { CheckCheck, Download, FilterX, RefreshCw } from "lucide-react";
import { useEffect, useState } from "react";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { DataTable, type Column } from "../components/ui/DataTable";
import { KpiCard } from "../components/ui/KpiCard";
import { PageHeader } from "../components/ui/PageHeader";
import { EmptyState } from "../components/ui/States";
import { FilterDate, FilterSelect, SearchInput, Toolbar } from "../components/ui/Toolbar";
import { useAuth } from "../context/AuthContext";
import { useToast } from "../context/ToastContext";
import { BillBulkActions } from "../features/bulk/BulkActions";
import { useSelection } from "../lib/useSelection";
import { api, fetchAllBills } from "../lib/api";
import { downloadText, toCsv } from "../lib/csv";
import { formatCompactCurrency, formatCurrency, formatDate, formatDateTime, humanize, todayIso } from "../lib/format";
import { href } from "../lib/router";
import { useAsync, useDebounced } from "../lib/useAsync";
import type { BillSummary, Carrier } from "../types";

const PAGE_SIZE = 50;

export function ApprovedPage() {
  const { showToast } = useToast();
  const { can } = useAuth();
  const [q, setQ] = useState("");
  const [carrier, setCarrier] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [sort, setSort] = useState("-updated_at");
  const [offset, setOffset] = useState(0);
  const [carriers, setCarriers] = useState<Carrier[]>([]);
  const [exporting, setExporting] = useState(false);
  const debouncedQ = useDebounced(q);

  useEffect(() => {
    api.carriers({ limit: 500 }).then((page) => setCarriers(page.items)).catch(() => setCarriers([]));
  }, []);
  useEffect(() => setOffset(0), [debouncedQ, carrier, from, to, sort]);

  const query = { status: ["approved"], q: debouncedQ || undefined, carrier_id: carrier || undefined, date_from: from || undefined, date_to: to || undefined, sort };
  const page = useAsync(() => api.bills({ ...query, limit: PAGE_SIZE, offset }), [debouncedQ, carrier, from, to, sort, offset]);
  const canBulk = can("bills:reaudit") || can("bills:delete");
  const selection = useSelection([debouncedQ, carrier, from, to].join("|"));
  const filtered = Boolean(debouncedQ || carrier || from || to);
  const metrics = useAsync(() => api.metrics(), []);

  async function exportCsv() {
    setExporting(true);
    try {
      const rows = await fetchAllBills(query);
      const csv = toCsv(
        ["invoice_id", "bill_number", "bill_date", "carrier_id", "carrier_name", "lane", "shipment_reference", "invoice_total", "approved_amount", "approval", "reviewed_by", "approved_at"],
        rows.map((row) => [row.id, row.bill_number, row.bill_date, row.carrier_id, row.carrier_name, row.lane, row.shipment_reference, row.total_amount, row.approved_amount ?? row.total_amount, row.resolution ? `dispute_${row.resolution}` : row.reviewed_by ? "reviewer" : "automatic", row.reviewed_by, row.updated_at]),
      );
      downloadText(`approved-for-payment-${todayIso()}.csv`, csv);
      showToast(`Exported ${rows.length} approved invoices.`, "success");
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Export failed.", "error");
    } finally {
      setExporting(false);
    }
  }

  const columns: Column<BillSummary>[] = [
    { key: "bill", header: "Invoice", sortKey: "bill_number", render: (row) => <div><p className="font-semibold">{row.bill_number}</p><p className="text-xs text-slate-500 dark:text-zinc-400">{row.carrier_name}</p></div> },
    { key: "date", header: "Bill date", sortKey: "bill_date", hideOnMobile: true, render: (row) => formatDate(row.bill_date) },
    {
      key: "how",
      header: "Approved by",
      hideOnMobile: true,
      render: (row) =>
        row.resolution ? <Badge tone="info">Dispute · {humanize(row.resolution)}</Badge> : row.reviewed_by ? <Badge>{row.reviewed_by}</Badge> : <Badge tone="good">Automatic</Badge>,
    },
    { key: "when", header: "Approved", sortKey: "updated_at", hideOnMobile: true, render: (row) => formatDateTime(row.updated_at) },
    { key: "billed", header: "Invoice total", sortKey: "total_amount", align: "right", render: (row) => <span className="tabular-nums text-slate-500 dark:text-zinc-400">{formatCurrency(row.total_amount, true)}</span> },
    { key: "payable", header: "Payable", align: "right", render: (row) => <span className="font-semibold tabular-nums">{formatCurrency(row.approved_amount ?? row.total_amount, true)}</span> },
  ];

  return (
    <>
      <PageHeader
        eyebrow="Workspace"
        title="Approved for payment"
        description="Invoices cleared by the audit or a reviewer, at the amount you owe. Export the list for your payment run."
        actions={
          <>
            <Button variant="secondary" onClick={page.reload} icon={<RefreshCw className="h-4 w-4" />}>Refresh</Button>
            <Button onClick={exportCsv} loading={exporting} disabled={!page.data?.total} icon={<Download className="h-4 w-4" />}>Export payment file</Button>
          </>
        }
      />
      <section className="grid gap-4 sm:grid-cols-3">
        <KpiCard label="Approved invoices" value={page.data?.total ?? "—"} icon={<CheckCheck className="h-4 w-4" />} tone="good" />
        <KpiCard label="Approved value" value={formatCompactCurrency(metrics.data?.approved_value)} />
        <KpiCard label="Auto-approval rate" value={metrics.data?.auto_approval_rate != null ? `${Math.round(metrics.data.auto_approval_rate * 100)}%` : "—"} detail="Of completed audits" />
      </section>
      <Card className="overflow-hidden">
        <Toolbar>
          <SearchInput value={q} onChange={setQ} placeholder="Search number, carrier or lane" className="lg:max-w-sm" />
          <FilterSelect label="Carrier" value={carrier} onChange={setCarrier}>
            <option value="">All carriers</option>
            {carriers.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
          </FilterSelect>
          <FilterDate label="Bill date from" value={from} onChange={setFrom} />
          <FilterDate label="to" value={to} onChange={setTo} />
          {filtered ? <Button variant="ghost" size="sm" icon={<FilterX className="h-3.5 w-3.5" />} onClick={() => { setQ(""); setCarrier(""); setFrom(""); setTo(""); }}>Clear</Button> : null}
        </Toolbar>
        {canBulk ? <BillBulkActions selected={selection.selected} onClear={selection.clear} onDone={() => void page.reload()} actions={["reaudit", "delete"]} /> : null}
        <DataTable
          rows={page.data?.items ?? []}
          columns={columns}
          loading={page.loading}
          error={page.error}
          onRetry={page.reload}
          sort={sort}
          onSortChange={setSort}
          getRowId={(row) => row.id}
          rowHref={(row) => href(`invoices/${encodeURIComponent(row.id)}`)}
          selection={canBulk ? { selected: selection.selected, onChange: selection.setSelected } : undefined}
          pagination={page.data ? { total: page.data.total, limit: PAGE_SIZE, offset, onChange: setOffset } : undefined}
          empty={<EmptyState icon={<CheckCheck className="h-5 w-5" />} title="No approved invoices" description="Invoices appear here once they pass audit or a reviewer approves them." />}
        />
      </Card>
    </>
  );
}
