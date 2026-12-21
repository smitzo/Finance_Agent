import { Download, FileInput, FilterX, RefreshCw } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Button, LinkButton } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { DataTable, type Column } from "../components/ui/DataTable";
import { PageHeader } from "../components/ui/PageHeader";
import { EmptyState, Notice } from "../components/ui/States";
import { StatusBadge, billStatuses, statusLabel } from "../components/ui/StatusBadge";
import { FilterDate, FilterSelect, SearchInput, Toolbar } from "../components/ui/Toolbar";
import { useAuth } from "../context/AuthContext";
import { useToast } from "../context/ToastContext";
import { IssueSummary } from "../features/bills/Findings";
import { BillBulkActions } from "../features/bulk/BulkActions";
import { api, fetchAllBills } from "../lib/api";
import { downloadText, toCsv } from "../lib/csv";
import { formatCurrency, formatDate, formatPercent, todayIso } from "../lib/format";
import { href, replaceParams } from "../lib/router";
import { useAsync, useDebounced, usePolling } from "../lib/useAsync";
import { useSelection } from "../lib/useSelection";
import type { BillSummary, Carrier } from "../types";

const PAGE_SIZE = 50;

export function InvoicesPage({ params }: { params: URLSearchParams }) {
  const { can } = useAuth();
  const { showToast } = useToast();
  const [q, setQ] = useState(params.get("q") ?? "");
  const [status, setStatus] = useState(params.get("status") ?? "");
  const [carrier, setCarrier] = useState(params.get("carrier") ?? "");
  const [from, setFrom] = useState(params.get("from") ?? "");
  const [to, setTo] = useState(params.get("to") ?? "");
  const [sort, setSort] = useState(params.get("sort") ?? "-created_at");
  const [offset, setOffset] = useState(Number(params.get("offset") ?? 0) || 0);
  const [carriers, setCarriers] = useState<Carrier[]>([]);
  const [exporting, setExporting] = useState(false);
  const debouncedQ = useDebounced(q, 350);

  // Global search in the top bar navigates here with a new ?q=.
  const externalQ = params.get("q") ?? "";
  const writtenQ = useRef(externalQ);
  useEffect(() => {
    if (externalQ !== writtenQ.current) {
      writtenQ.current = externalQ;
      setQ(externalQ);
    }
  }, [externalQ]);

  useEffect(() => {
    api.carriers({ limit: 500 }).then((page) => setCarriers(page.items)).catch(() => setCarriers([]));
  }, []);

  useEffect(() => {
    setOffset(0);
  }, [debouncedQ, status, carrier, from, to, sort]);

  useEffect(() => {
    writtenQ.current = debouncedQ;
    replaceParams({ q: debouncedQ || undefined, status: status || undefined, carrier: carrier || undefined, from: from || undefined, to: to || undefined, sort: sort !== "-created_at" ? sort : undefined, offset: offset ? String(offset) : undefined });
  }, [debouncedQ, status, carrier, from, to, sort, offset]);

  const query = {
    q: debouncedQ || undefined,
    status: status ? status.split(",") : undefined,
    carrier_id: carrier || undefined,
    date_from: from || undefined,
    date_to: to || undefined,
    sort,
  };
  const { data, error, loading, reload } = useAsync(() => api.bills({ ...query, limit: PAGE_SIZE, offset }), [debouncedQ, status, carrier, from, to, sort, offset]);
  const rows = data?.items ?? [];
  const polling = usePolling(() => void reload(), 5000, rows.some((row) => row.status === "pending" || row.status === "processing"), 10 * 60_000);

  const filtered = Boolean(debouncedQ || status || carrier || from || to);
  const canBulk = can("bills:review") || can("bills:reaudit") || can("bills:delete");
  const selection = useSelection([debouncedQ, status, carrier, from, to].join("|"));

  async function exportCsv() {
    setExporting(true);
    try {
      const all = await fetchAllBills(query);
      const csv = toCsv(
        ["id", "bill_number", "bill_date", "carrier_id", "carrier_name", "shipment_reference", "lane", "total_amount", "approved_amount", "status", "decision", "confidence_score", "top_issue"],
        all.map((bill) => [bill.id, bill.bill_number, bill.bill_date, bill.carrier_id, bill.carrier_name, bill.shipment_reference, bill.lane, bill.total_amount, bill.approved_amount, bill.status, bill.decision, bill.confidence_score, bill.issues[0]?.code ?? ""]),
      );
      downloadText(`invoices-${todayIso()}.csv`, csv);
      showToast(`Exported ${all.length} invoices.`, "success");
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Export failed.", "error");
    } finally {
      setExporting(false);
    }
  }

  const columns: Column<BillSummary>[] = [
    {
      key: "bill",
      header: "Invoice",
      sortKey: "bill_number",
      render: (row) => (
        <div className="min-w-0">
          <p className="font-semibold">{row.bill_number}</p>
          <p className="text-xs text-slate-500 dark:text-zinc-400">{row.id}</p>
        </div>
      ),
    },
    { key: "carrier", header: "Carrier", render: (row) => <div className="min-w-0"><p className="max-w-[220px] truncate font-medium">{row.carrier_name}</p><p className="text-xs text-slate-500 dark:text-zinc-400">{row.lane ?? "—"}{row.shipment_reference ? ` · ${row.shipment_reference}` : ""}</p></div> },
    { key: "date", header: "Bill date", sortKey: "bill_date", hideOnMobile: true, render: (row) => formatDate(row.bill_date) },
    { key: "issue", header: "Top finding", hideOnMobile: true, className: "max-w-[220px]", render: (row) => <IssueSummary issues={row.issues} /> },
    { key: "confidence", header: "Confidence", hideOnMobile: true, align: "right", render: (row) => <span className="tabular-nums text-slate-600 dark:text-zinc-300">{formatPercent(row.confidence_score)}</span> },
    { key: "amount", header: "Amount", sortKey: "total_amount", align: "right", render: (row) => <span className="font-semibold tabular-nums">{formatCurrency(row.total_amount, true)}</span> },
    { key: "status", header: "Status", render: (row) => <StatusBadge status={row.status} /> },
  ];

  return (
    <>
      <PageHeader
        eyebrow="Workspace"
        title="Invoices"
        description="Every carrier invoice and its audit outcome. Click a row for evidence, history and actions."
        actions={
          <>
            <Button variant="secondary" onClick={reload} icon={<RefreshCw className={`h-4 w-4 ${loading ? "animate-spin motion-reduce:animate-none" : ""}`} />}>Refresh</Button>
            <Button variant="secondary" onClick={exportCsv} loading={exporting} icon={<Download className="h-4 w-4" />} disabled={!data?.total}>Export CSV</Button>
            {can("bills:write") ? <LinkButton href={href("intake")} icon={<FileInput className="h-4 w-4" />}>Add invoices</LinkButton> : null}
          </>
        }
      />
      {polling.stalled ? (
        <Notice tone="warning" action={<Button size="sm" variant="secondary" onClick={polling.resume}>Check again</Button>}>
          Some invoices are still queued after 10 minutes. The audit worker may be starting or busy.
        </Notice>
      ) : null}
      <Card className="overflow-hidden">
        <Toolbar>
          <SearchInput value={q} onChange={setQ} placeholder="Search number, carrier, lane, shipment or ID" className="lg:max-w-sm" />
          <FilterSelect label="Status" value={status} onChange={setStatus}>
            <option value="">All statuses</option>
            <option value="awaiting_review,failed">Needs attention</option>
            <option value="pending,processing">In progress</option>
            {billStatuses.map((item) => <option key={item} value={item}>{statusLabel(item)}</option>)}
          </FilterSelect>
          <FilterSelect label="Carrier" value={carrier} onChange={setCarrier}>
            <option value="">All carriers</option>
            {carriers.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
          </FilterSelect>
          <FilterDate label="From" value={from} onChange={setFrom} />
          <FilterDate label="To" value={to} onChange={setTo} />
          {filtered ? (
            <Button variant="ghost" size="sm" icon={<FilterX className="h-3.5 w-3.5" />} onClick={() => { setQ(""); setStatus(""); setCarrier(""); setFrom(""); setTo(""); }}>Clear</Button>
          ) : null}
        </Toolbar>
        {canBulk ? (
          <BillBulkActions
            selected={selection.selected}
            onClear={selection.clear}
            onDone={() => void reload()}
            actions={["approve", "dispute", "reject", "reaudit", "delete"]}
          />
        ) : null}
        <DataTable
          columns={columns}
          rows={rows}
          getRowId={(row) => row.id}
          loading={loading}
          error={error}
          onRetry={reload}
          sort={sort}
          onSortChange={setSort}
          rowHref={(row) => href(`invoices/${encodeURIComponent(row.id)}`)}
          selection={canBulk ? { selected: selection.selected, onChange: selection.setSelected, isSelectable: (row) => row.status !== "processing" } : undefined}
          pagination={data ? { total: data.total, limit: PAGE_SIZE, offset, onChange: setOffset } : undefined}
          empty={
            filtered ? (
              <EmptyState icon={<FilterX className="h-5 w-5" />} title="No invoices match these filters" description="Change or clear the filters to see more." />
            ) : (
              <EmptyState
                title="No invoices yet"
                description="Enter an invoice by hand or import a CSV/JSON batch from your ERP."
                action={can("bills:write") ? <LinkButton href={href("intake")} icon={<FileInput className="h-4 w-4" />}>Add invoices</LinkButton> : undefined}
              />
            )
          }
        />
      </Card>
    </>
  );
}
