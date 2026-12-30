import type { BillInput, BillLineInput } from "../types";
import { extraTotal, parseExtras } from "./extraCharges";

export const TEMPLATE_HEADERS = [
  "bill_number", "bill_date", "carrier_id", "carrier_name", "lr_number", "vehicle_number", "shipment_reference", "lane",
  "billing_unit", "billed_weight_kg", "rate_per_kg", "base_charge", "fuel_surcharge", "extra_charges", "gst_amount",
  "total_amount", "idempotency_key",
];

/** One invoice for one trip, then one invoice for two trips with its GST and total on the first row. */
export const TEMPLATE_ROWS = [
  ["KRW/26-27/00412", "2026-10-14", "", "Konkan Roadways Pvt Ltd", "LR-7781", "MH12AB1234", "", "DEL-BOM", "kg", "850", "12.00", "10200", "816", "pickup:150", "2010", "13176", ""],
  ["KRW/26-27/OCT", "2026-10-31", "", "Konkan Roadways Pvt Ltd", "LR-7802", "MH12AB1234", "", "DEL-BOM", "kg", "1000", "12.00", "12000", "960", "", "3888", "25488", ""],
  ["KRW/26-27/OCT", "2026-10-31", "", "Konkan Roadways Pvt Ltd", "LR-7815", "MH14CD5678", "", "DEL-BOM", "kg", "666.67", "12.00", "8000", "640", "", "", "", ""],
];

export const MAX_LINES = 500;

/** One invoice read from a file: ready to send, or with the reasons it cannot be. */
export type ParsedBill = { rows: number[]; bill_number: string; input: BillInput | null; errors: string[] };

type Row = { row: number; record: Record<string, unknown> };

const text = (record: Record<string, unknown>, key: string) => (record[key] == null ? "" : String(record[key]).trim());

function num(value: unknown): number | null {
  if (value === null || value === undefined || value === "") return null;
  const parsed = Number(String(value).replace(/[₹,\s]/g, ""));
  return Number.isFinite(parsed) ? parsed : null;
}

function normalizeDate(value: string): string | null {
  if (/^\d{4}-\d{2}-\d{2}$/.test(value)) return value;
  const match = value.match(/^(\d{1,2})[/-](\d{1,2})[/-](\d{4})$/);
  if (match) return `${match[3]}-${match[2].padStart(2, "0")}-${match[1].padStart(2, "0")}`;
  return null;
}

function readLine(record: Record<string, unknown>): { line: BillLineInput | null; errors: string[] } {
  const errors: string[] = [];
  if (text(record, "lane").length < 3) errors.push("lane missing");
  const unit = text(record, "billing_unit").toUpperCase() === "FTL" ? "FTL" : "kg";
  const weight = num(record.billed_weight_kg);
  const rate = num(record.rate_per_kg);
  const base = num(record.base_charge);
  const extras = parseExtras(record.extra_charges);
  if (!extras) errors.push("extra_charges must look like pickup:150; loading:200");
  if (!weight || weight <= 0) errors.push("billed_weight_kg must be > 0");
  if (unit === "kg" && (!rate || rate <= 0)) errors.push("rate_per_kg required for per-kg bills");
  if (base == null || base < 0) errors.push("base_charge missing");
  if (errors.length) return { line: null, errors };
  return {
    errors,
    line: {
      lr_number: text(record, "lr_number") || null,
      vehicle_number: text(record, "vehicle_number") || null,
      shipment_reference: text(record, "shipment_reference") || null,
      lane: text(record, "lane").toUpperCase(),
      billing_unit: unit,
      billed_weight_kg: weight!,
      rate_per_kg: rate,
      base_charge: base!,
      fuel_surcharge: num(record.fuel_surcharge) ?? 0,
      ...(extras?.length ? { extra_charges: extras } : {}),
    },
  };
}

const lineAmount = (line: BillLineInput) => line.base_charge + line.fuel_surcharge + extraTotal(line.extra_charges);

/**
 * GST and total of an invoice spread over several rows. Files either repeat the
 * invoice's amounts on every row (or give them once), or give each row its own
 * share; whichever adds up with the charges is meant.
 */
function billAmounts(rows: Row[], lines: BillLineInput[]): { gst: number; total: number | null } {
  const read = (key: string) => rows.map(({ record }) => num(record[key])).filter((value): value is number => value !== null);
  const [gsts, totals] = [read("gst_amount"), read("total_amount")];
  const sum = (values: number[]) => Math.round(values.reduce((a, b) => a + b, 0) * 100) / 100;
  const same = (values: number[]) => values.every((value) => value === values[0]);
  const whole = { gst: gsts[0] ?? 0, total: totals[0] ?? null };
  const shares = { gst: sum(gsts), total: totals.length ? sum(totals) : null };
  const addsUp = (amounts: { gst: number; total: number | null }) =>
    amounts.total != null && Math.abs(sum(lines.map(lineAmount)) + amounts.gst - amounts.total) <= 1;
  if (same(gsts) && same(totals)) return !addsUp(whole) && addsUp(shares) ? shares : whole;
  return shares;
}

function readBill(rows: Row[], lineRecords: Record<string, unknown>[]): ParsedBill {
  const first = rows[0].record;
  const errors: string[] = [];
  const numbers = rows.map(({ row }) => row);
  const result = { rows: numbers, bill_number: text(first, "bill_number") };
  const date = normalizeDate(text(first, "bill_date"));
  if (!text(first, "bill_number")) errors.push("bill_number missing");
  if (!text(first, "carrier_name")) errors.push("carrier_name missing");
  if (!date) errors.push("bill_date must be YYYY-MM-DD or DD/MM/YYYY");
  if (rows.some(({ record }) => text(record, "bill_date") && normalizeDate(text(record, "bill_date")) !== date)) {
    errors.push("rows of this invoice have different dates");
  }
  if (lineRecords.length > MAX_LINES) errors.push(`at most ${MAX_LINES} lorry receipts per invoice`);
  const read = lineRecords.map(readLine);
  read.forEach(({ errors: problems }, index) => {
    if (!problems.length) return;
    const where = lineRecords.length === 1 ? "" : rows.length > 1 ? `row ${numbers[index]}: ` : `line ${index + 1}: `;
    errors.push(where + problems.join(", "));
  });
  const lines = read.flatMap(({ line }) => (line ? [line] : []));
  const { gst, total } = billAmounts(rows, lines);
  if (!total || total <= 0) errors.push("total_amount must be > 0");
  if (errors.length) return { ...result, input: null, errors };
  return {
    ...result,
    errors,
    input: {
      bill_number: text(first, "bill_number"),
      bill_date: date!,
      carrier_id: text(first, "carrier_id") || null,
      carrier_name: text(first, "carrier_name"),
      ...(lines.length === 1 ? lines[0] : { lines }),
      gst_amount: gst,
      total_amount: total!,
      ...(text(first, "idempotency_key") ? { idempotency_key: text(first, "idempotency_key") } : {}),
      ...(text(first, "id") ? { id: text(first, "id") } : {}),
    },
  };
}

/**
 * Invoices from the rows of a file. Rows with the same carrier and bill number
 * are one invoice with a lorry receipt each; a JSON record may instead carry
 * its own `lines`.
 */
export function readBills(records: Record<string, unknown>[], firstRow = 2): ParsedBill[] {
  const groups = new Map<string, Row[]>();
  records.forEach((record, index) => {
    const number = text(record, "bill_number").toUpperCase();
    const carrier = (text(record, "carrier_id") || text(record, "carrier_name")).toUpperCase();
    const key = number && !Array.isArray(record.lines) ? `${carrier}|${number}` : `row ${index}`;
    groups.set(key, [...(groups.get(key) ?? []), { row: index + firstRow, record }]);
  });
  return [...groups.values()].map((rows) => {
    const own = rows[0].record.lines;
    return readBill(rows, Array.isArray(own) && own.length ? (own as Record<string, unknown>[]) : rows.map(({ record }) => record));
  });
}

/** Batches small enough for one request: at most 200 invoices and 2,000 lorry receipts. */
export function batches(bills: BillInput[]): BillInput[][] {
  const result: BillInput[][] = [];
  let lines = 0;
  for (const bill of bills) {
    const size = bill.lines?.length ?? 1;
    if (!result.length || result[result.length - 1].length >= 200 || lines + size > 2000) {
      result.push([]);
      lines = 0;
    }
    result[result.length - 1].push(bill);
    lines += size;
  }
  return result;
}
