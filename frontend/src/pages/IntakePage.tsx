import { CheckCircle2, Download, FileJson, FilePlus2, FileSpreadsheet, RotateCcw, Upload, XCircle } from "lucide-react";
import { useEffect, useRef, useState, type ChangeEvent, type DragEvent } from "react";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { InfoTip } from "../components/ui/InfoTip";
import { Card, CardBody } from "../components/ui/Card";
import { PageHeader } from "../components/ui/PageHeader";
import { Tabs } from "../components/ui/Tabs";
import { useToast } from "../context/ToastContext";
import { BillForm, emptyBillForm, toBillInput, validateBillForm, type BillFormErrors, type BillFormState } from "../features/bills/BillForm";
import { api } from "../lib/api";
import { csvToObjects, downloadText, toCsv } from "../lib/csv";
import { parseExtras } from "../lib/extraCharges";
import { formatCurrency } from "../lib/format";
import { href, navigate } from "../lib/router";
import type { BillInput, BulkIngestResult } from "../types";

const TEMPLATE_HEADERS = [
  "bill_number",
  "bill_date",
  "carrier_id",
  "carrier_name",
  "shipment_reference",
  "lane",
  "billing_unit",
  "billed_weight_kg",
  "rate_per_kg",
  "base_charge",
  "fuel_surcharge",
  "gst_amount",
  "total_amount",
  "idempotency_key",
  "extra_charges",
];

const TEMPLATE_ROWS = [
  ["KRW/25-26/00412", "2025-10-14", "", "Konkan Roadways Pvt Ltd", "", "DEL-BOM", "kg", "850", "12.00", "10200", "816", "2010", "13176", "erp-ap-00412", "pickup:150"],
];

type ParsedRow = { line: number; input: BillInput | null; errors: string[] };

function num(value: unknown): number | null {
  if (value === null || value === undefined || value === "") return null;
  const parsed = Number(String(value).replace(/[₹,\s]/g, ""));
  return Number.isFinite(parsed) ? parsed : null;
}

function normalizeDate(value: string): string | null {
  const text = value.trim();
  if (/^\d{4}-\d{2}-\d{2}$/.test(text)) return text;
  const match = text.match(/^(\d{1,2})[/-](\d{1,2})[/-](\d{4})$/);
  if (match) return `${match[3]}-${match[2].padStart(2, "0")}-${match[1].padStart(2, "0")}`;
  return null;
}

function toRow(record: Record<string, unknown>, line: number): ParsedRow {
  const errors: string[] = [];
  const text = (key: string) => (record[key] == null ? "" : String(record[key]).trim());
  const date = normalizeDate(text("bill_date"));
  if (!text("bill_number")) errors.push("bill_number missing");
  if (!text("carrier_name")) errors.push("carrier_name missing");
  if (!date) errors.push("bill_date must be YYYY-MM-DD or DD/MM/YYYY");
  if (text("lane").length < 3) errors.push("lane missing");
  const unit = text("billing_unit").toUpperCase() === "FTL" ? "FTL" : "kg";
  const weight = num(record.billed_weight_kg);
  const rate = num(record.rate_per_kg);
  const base = num(record.base_charge);
  const fsc = num(record.fuel_surcharge) ?? 0;
  const gst = num(record.gst_amount) ?? 0;
  const total = num(record.total_amount);
  const extras = parseExtras(record.extra_charges);
  if (!extras) errors.push("extra_charges must look like pickup:150; loading:200");
  if (!weight || weight <= 0) errors.push("billed_weight_kg must be > 0");
  if (unit === "kg" && (!rate || rate <= 0)) errors.push("rate_per_kg required for per-kg bills");
  if (base == null || base < 0) errors.push("base_charge missing");
  if (!total || total <= 0) errors.push("total_amount must be > 0");
  if (errors.length) return { line, input: null, errors };
  return {
    line,
    errors,
    input: {
      bill_number: text("bill_number"),
      bill_date: date!,
      carrier_id: text("carrier_id") || null,
      carrier_name: text("carrier_name"),
      shipment_reference: text("shipment_reference") || null,
      lane: text("lane").toUpperCase(),
      billing_unit: unit,
      billed_weight_kg: weight!,
      rate_per_kg: rate,
      base_charge: base!,
      fuel_surcharge: fsc,
      ...(extras?.length ? { extra_charges: extras } : {}),
      gst_amount: gst,
      total_amount: total!,
      ...(text("idempotency_key") ? { idempotency_key: text("idempotency_key") } : {}),
      ...(text("id") ? { id: text("id") } : {}),
    },
  };
}

export function IntakePage({ params }: { params: URLSearchParams }) {
  const [tab, setTab] = useState("manual");
  const shipmentId = params.get("shipment");
  return (
    <>
      <PageHeader
        eyebrow="Audit"
        title="Add invoices"
        description="Invoices are saved immediately and audited in the background against your contracts, shipments and BOLs."
      />
      <Card className="overflow-hidden">
        <div className="px-5 pt-2">
          <Tabs
            active={tab}
            onChange={setTab}
            tabs={[
              { id: "manual", label: "Enter manually", icon: <FilePlus2 className="h-4 w-4" /> },
              { id: "import", label: "Import CSV or JSON", icon: <Upload className="h-4 w-4" /> },
            ]}
          />
        </div>
        {tab === "manual" ? <ManualEntry shipmentId={shipmentId} /> : <BatchImport />}
      </Card>
    </>
  );
}

function ManualEntry({ shipmentId }: { shipmentId: string | null }) {
  const { showToast } = useToast();
  const [form, setForm] = useState<BillFormState>(emptyBillForm);
  const [errors, setErrors] = useState<BillFormErrors>({});
  const [busy, setBusy] = useState(false);

  // Arriving from a shipment page pre-fills the carrier, shipment and lane.
  useEffect(() => {
    if (!shipmentId) return;
    api
      .shipment(shipmentId)
      .then((shipment) =>
        setForm((current) => ({
          ...current,
          carrier_id: shipment.carrier_id,
          carrier_name: shipment.carrier_name,
          shipment_reference: shipment.id,
          lane: shipment.lane,
          billed_weight_kg: Math.max(0, (shipment.delivered_weight_kg || shipment.total_weight_kg || 0) - shipment.billed_weight_kg) || null,
        })),
      )
      .catch(() => undefined);
  }, [shipmentId]);

  async function submit(openAfter: boolean) {
    const nextErrors = validateBillForm(form);
    setErrors(nextErrors);
    if (Object.keys(nextErrors).length) {
      showToast("Fix the highlighted fields first.", "error");
      return;
    }
    setBusy(true);
    try {
      const result = await api.createBill(toBillInput(form));
      showToast(`${form.bill_number} received and queued for audit.`, "success");
      if (openAfter) navigate(`invoices/${encodeURIComponent(result.id)}`);
      else {
        setForm({ ...emptyBillForm(), carrier_id: form.carrier_id, carrier_name: form.carrier_name });
        setErrors({});
      }
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Could not save the invoice.", "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <CardBody>
        <div className="max-w-4xl">
          <BillForm value={form} onChange={setForm} errors={errors} />
        </div>
      </CardBody>
      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 px-5 py-4 dark:border-white/10">
        <p className="text-xs text-slate-500 dark:text-zinc-400">Duplicate bill numbers for the same carrier are rejected automatically.</p>
        <div className="flex flex-wrap gap-2">
          <Button variant="ghost" onClick={() => { setForm(emptyBillForm()); setErrors({}); }} icon={<RotateCcw className="h-4 w-4" />}>Reset</Button>
          <Button variant="secondary" loading={busy} onClick={() => submit(false)}>Save and add another</Button>
          <Button loading={busy} onClick={() => submit(true)} icon={<FilePlus2 className="h-4 w-4" />}>Save and open</Button>
        </div>
      </div>
    </>
  );
}

function BatchImport() {
  const { showToast } = useToast();
  const fileRef = useRef<HTMLInputElement>(null);
  const [fileName, setFileName] = useState<string | null>(null);
  const [rows, setRows] = useState<ParsedRow[]>([]);
  const [result, setResult] = useState<BulkIngestResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [dragging, setDragging] = useState(false);

  async function readFile(file: File) {
    setResult(null);
    setFileName(file.name);
    try {
      const text = await file.text();
      let records: Record<string, unknown>[];
      if (file.name.toLowerCase().endsWith(".json") || text.trim().startsWith("[") || text.trim().startsWith("{")) {
        const parsed = JSON.parse(text);
        records = Array.isArray(parsed) ? parsed : [parsed];
      } else {
        records = csvToObjects(text);
      }
      if (!records.length) throw new Error("The file has no rows.");
      if (records.length > 1000) throw new Error("Import at most 1,000 invoices per file.");
      setRows(records.map((record, index) => toRow(record, index + 2)));
    } catch (error) {
      setRows([]);
      showToast(error instanceof Error ? `Could not read ${file.name}: ${error.message}` : "Could not read the file.", "error");
    }
  }

  function onFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (file) void readFile(file);
    event.target.value = "";
  }

  function onDrop(event: DragEvent) {
    event.preventDefault();
    setDragging(false);
    const file = event.dataTransfer.files?.[0];
    if (file) void readFile(file);
  }

  const valid = rows.filter((row) => row.input);
  const invalid = rows.filter((row) => !row.input);

  async function submit() {
    if (!valid.length) return;
    setBusy(true);
    try {
      const inputs = valid.map((row) => row.input!);
      const chunks: BillInput[][] = [];
      for (let index = 0; index < inputs.length; index += 200) chunks.push(inputs.slice(index, index + 200));
      const combined: BulkIngestResult = { total: 0, accepted: 0, rejected: 0, items: [] };
      for (const chunk of chunks) {
        const response = await api.createBills(chunk);
        combined.total += response.total;
        combined.accepted += response.accepted;
        combined.rejected += response.rejected;
        combined.items.push(...response.items);
      }
      setResult(combined);
      showToast(`${combined.accepted} invoices queued, ${combined.rejected} rejected.`, combined.rejected ? "info" : "success");
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Import failed.", "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <CardBody className="grid gap-5">
      <div
        onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        className={`grid place-items-center rounded-2xl border-2 border-dashed px-6 py-10 text-center transition ${dragging ? "border-emerald-500 bg-emerald-50/60 dark:bg-white/[0.04]" : "border-slate-200 dark:border-white/10"}`}
      >
        <span className="grid h-12 w-12 place-items-center rounded-2xl bg-slate-100 text-slate-600 dark:bg-white/10 dark:text-zinc-200"><FileSpreadsheet className="h-5 w-5" /></span>
        <p className="mt-3 text-sm font-semibold">Drop a CSV or JSON file, or choose one</p>
        <p className="mt-1 max-w-lg text-xs text-slate-500 dark:text-zinc-400">One invoice per row. Dates may be YYYY-MM-DD or DD/MM/YYYY. Write extra charges as pickup:150; loading:200. Leave carrier_id empty if your ERP does not have it — the audit matches the carrier by name.</p>
        <div className="mt-4 flex flex-wrap justify-center gap-2">
          <span className="inline-flex items-center gap-1">
            <Button variant="secondary" icon={<Upload className="h-4 w-4" />} onClick={() => fileRef.current?.click()}>Choose file</Button>
            <InfoTip label="Import limits">
              Up to 1,000 invoices per file, as CSV or JSON exported from your ERP. Download the template for the expected columns.
            </InfoTip>
          </span>
          <Button variant="ghost" icon={<Download className="h-4 w-4" />} onClick={() => downloadText("freightflow-invoice-template.csv", toCsv(TEMPLATE_HEADERS, TEMPLATE_ROWS))}>Download CSV template</Button>
        </div>
        <input ref={fileRef} type="file" accept=".csv,.json,text/csv,application/json" className="hidden" onChange={onFile} />
      </div>

      {rows.length ? (
        <div className="grid gap-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <span className="flex items-center gap-1.5 font-semibold">{fileName?.endsWith(".json") ? <FileJson className="h-4 w-4" /> : <FileSpreadsheet className="h-4 w-4" />}{fileName}</span>
              <Badge tone="good">{valid.length} ready</Badge>
              {invalid.length ? <Badge tone="danger">{invalid.length} with errors</Badge> : null}
            </div>
            <div className="flex gap-2">
              <Button variant="ghost" onClick={() => { setRows([]); setResult(null); setFileName(null); }}>Clear</Button>
              <Button onClick={submit} loading={busy} disabled={!valid.length || Boolean(result)} icon={<Upload className="h-4 w-4" />}>Import {valid.length} invoices</Button>
            </div>
          </div>
          <div className="max-h-[480px] overflow-auto rounded-xl border border-slate-200 dark:border-white/10">
            <table className="w-full min-w-[820px] text-left text-sm">
              <thead className="sticky top-0 bg-slate-50 text-[11px] uppercase tracking-wide text-slate-500 dark:bg-forest-900 dark:text-zinc-400">
                <tr><th className="px-3 py-2">Row</th><th className="px-3 py-2">Bill number</th><th className="px-3 py-2">Carrier</th><th className="px-3 py-2">Date</th><th className="px-3 py-2">Lane</th><th className="px-3 py-2 text-right">Total</th><th className="px-3 py-2">Result</th></tr>
              </thead>
              <tbody>
                {rows.map((row) => {
                  // The bulk API returns results in submission order.
                  const outcome = row.input && result ? result.items[valid.indexOf(row)] : undefined;
                  return (
                    <tr key={row.line} className="border-t border-slate-100 dark:border-white/5">
                      <td className="px-3 py-2 text-slate-400">{row.line}</td>
                      <td className="px-3 py-2 font-medium">{row.input?.bill_number ?? "—"}</td>
                      <td className="px-3 py-2">{row.input?.carrier_name ?? "—"}</td>
                      <td className="px-3 py-2">{row.input?.bill_date ?? "—"}</td>
                      <td className="px-3 py-2">{row.input?.lane ?? "—"}</td>
                      <td className="px-3 py-2 text-right tabular-nums">{row.input ? formatCurrency(row.input.total_amount, true) : "—"}</td>
                      <td className="px-3 py-2 text-xs">
                        {!row.input ? (
                          <span className="flex items-start gap-1 text-rose-600 dark:text-rose-300"><XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />{row.errors.join("; ")}</span>
                        ) : outcome ? (
                          outcome.accepted ? (
                            <a href={href(`invoices/${encodeURIComponent(outcome.id)}`)} className="flex items-center gap-1 text-emerald-700 hover:underline dark:text-emerald-300"><CheckCircle2 className="h-3.5 w-3.5" />Queued · {outcome.id}</a>
                          ) : (
                            <span className="flex items-start gap-1 text-rose-600 dark:text-rose-300"><XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />{outcome.error ?? outcome.status}</span>
                          )
                        ) : (
                          <span className="text-slate-500">Ready</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {result ? (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-emerald-50 px-4 py-3 text-sm text-emerald-900 dark:bg-emerald-400/10 dark:text-emerald-100">
              <span>{result.accepted} of {result.total} invoices queued for audit.</span>
              <a href={href("invoices", { status: "pending,processing" })} className="font-semibold hover:underline">Watch progress</a>
            </div>
          ) : null}
        </div>
      ) : null}
    </CardBody>
  );
}
