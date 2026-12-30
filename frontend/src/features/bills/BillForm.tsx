import { Calculator, ChevronDown, Info, Plus, Trash2, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Button, focusRing } from "../../components/ui/Button";
import { Input, NumberInput, Select } from "../../components/ui/Input";
import { api } from "../../lib/api";
import { MAX_LINES } from "../../lib/billImport";
import { EXTRA_LABELS, extraTotal, payableExtras } from "../../lib/extraCharges";
import { formatCurrency, formatNumber, todayIso } from "../../lib/format";
import { pickRateRow, slabWeight, weightRange } from "../../lib/rates";
import type { Bill, BillInput, BillLineInput, Carrier, Contract, ExtraCharge, RateRow, Shipment } from "../../types";

type ExtraDraft = { type: ExtraCharge["type"]; amount: number | null };

export type BillLineState = {
  key: number;
  lr_number: string;
  vehicle_number: string;
  shipment_reference: string;
  lane: string;
  billing_unit: "kg" | "FTL";
  billed_weight_kg: number | null;
  rate_per_kg: number | null;
  base_charge: number | null;
  fuel_surcharge: number | null;
  extra_charges: ExtraDraft[];
  /** The contract's GST percent, once the line was calculated from it. */
  gst_percent?: number;
};

export type BillFormState = {
  carrier_id: string;
  carrier_name: string;
  bill_number: string;
  bill_date: string;
  lines: BillLineState[];
  gst_amount: number | null;
  total_amount: number | null;
};

let lastKey = 0;

export const emptyLine = (): BillLineState => ({
  key: (lastKey += 1),
  lr_number: "",
  vehicle_number: "",
  shipment_reference: "",
  lane: "",
  billing_unit: "kg",
  billed_weight_kg: null,
  rate_per_kg: null,
  base_charge: null,
  fuel_surcharge: null,
  extra_charges: [],
});

export const emptyBillForm = (): BillFormState => ({
  carrier_id: "",
  carrier_name: "",
  bill_number: "",
  bill_date: todayIso(),
  lines: [emptyLine()],
  gst_amount: null,
  total_amount: null,
});

export function billFormFrom(bill: Bill): BillFormState {
  return {
    carrier_id: bill.carrier_id ?? "",
    carrier_name: bill.carrier_name,
    bill_number: bill.bill_number,
    bill_date: bill.bill_date ?? todayIso(),
    lines: bill.lines.map((line) => ({
      key: (lastKey += 1),
      lr_number: line.lr_number ?? "",
      vehicle_number: line.vehicle_number ?? "",
      shipment_reference: line.shipment_reference ?? "",
      lane: line.lane ?? "",
      billing_unit: line.billing_unit === "FTL" ? "FTL" : "kg",
      billed_weight_kg: line.billed_weight_kg,
      rate_per_kg: line.rate_per_kg,
      base_charge: line.base_charge,
      fuel_surcharge: line.fuel_surcharge,
      extra_charges: line.extra_charges,
    })),
    gst_amount: bill.gst_amount,
    total_amount: bill.total_amount,
  };
}

type LineErrors = Partial<Record<keyof BillLineState, string>>;
export type BillFormErrors = Partial<Record<Exclude<keyof BillFormState, "lines">, string>> & { lines?: Record<number, LineErrors> };

function validateLine(line: BillLineState): LineErrors {
  const errors: LineErrors = {};
  if (line.lane.trim().length < 3) errors.lane = "Lane is required (e.g. DEL-BOM).";
  if (!line.billed_weight_kg || line.billed_weight_kg <= 0) errors.billed_weight_kg = "Weight must be above zero.";
  if (line.billing_unit === "kg" && (!line.rate_per_kg || line.rate_per_kg <= 0)) errors.rate_per_kg = "Per-kg bills need a rate.";
  if (line.base_charge == null || line.base_charge < 0) errors.base_charge = "Required.";
  if (line.fuel_surcharge == null || line.fuel_surcharge < 0) errors.fuel_surcharge = "Required (0 if none).";
  if (line.extra_charges.some((extra) => !extra.amount || extra.amount <= 0)) errors.extra_charges = "Give each extra charge an amount, or remove it.";
  return errors;
}

export function validateBillForm(form: BillFormState): BillFormErrors {
  const errors: BillFormErrors = {};
  if (!form.carrier_name.trim()) errors.carrier_name = "Carrier name is required.";
  if (!form.bill_number.trim()) errors.bill_number = "Bill number is required.";
  if (!form.bill_date) errors.bill_date = "Bill date is required.";
  const lines = form.lines.map((line) => [line.key, validateLine(line)] as const).filter(([, found]) => Object.keys(found).length);
  if (lines.length) errors.lines = Object.fromEntries(lines);
  if (form.gst_amount == null || form.gst_amount < 0) errors.gst_amount = "Required (0 under reverse charge).";
  if (!form.total_amount || form.total_amount <= 0) errors.total_amount = "Total must be above zero.";
  return errors;
}

/** The errors last shown that still hold, so a corrected field stops being marked. */
function remaining<T extends object>(shown: T, now: T): T {
  return Object.fromEntries(Object.entries(shown).filter(([key]) => key in now)) as T;
}

function stillWrong(shown: BillFormErrors, form: BillFormState): BillFormErrors {
  const now = validateBillForm(form);
  const left = remaining(shown, now);
  if (left.lines) {
    left.lines = Object.fromEntries(Object.entries(left.lines).flatMap(([key, found]) => {
      const lineLeft = remaining(found, now.lines?.[Number(key)] ?? {});
      return Object.keys(lineLeft).length ? [[key, lineLeft]] : [];
    }));
  }
  return left;
}

function toLineInput(line: BillLineState): BillLineInput {
  return {
    lr_number: line.lr_number.trim() || null,
    vehicle_number: line.vehicle_number.trim().toUpperCase() || null,
    shipment_reference: line.shipment_reference.trim() || null,
    lane: line.lane.trim().toUpperCase(),
    billing_unit: line.billing_unit,
    billed_weight_kg: line.billed_weight_kg ?? 0,
    rate_per_kg: line.billing_unit === "FTL" ? line.rate_per_kg || null : line.rate_per_kg,
    base_charge: line.base_charge ?? 0,
    fuel_surcharge: line.fuel_surcharge ?? 0,
    extra_charges: line.extra_charges.map(({ type, amount }) => ({ type, amount: amount ?? 0 })),
  };
}

/** ``wasMany``: the stored bill has several lines, so even one that is left replaces them. */
export function toBillInput(form: BillFormState, wasMany = false): BillInput {
  const lines = form.lines.map(toLineInput);
  return {
    carrier_id: form.carrier_id || null,
    carrier_name: form.carrier_name.trim(),
    bill_number: form.bill_number.trim(),
    bill_date: form.bill_date,
    ...(lines.length > 1 || wasMany ? { lines } : lines[0]),
    gst_amount: form.gst_amount ?? 0,
    total_amount: form.total_amount ?? 0,
  };
}

const round = (value: number) => Math.round(value);
const paise = (value: number) => Math.round(value * 100) / 100;
const lineAmount = (line: BillLineState) => (line.base_charge ?? 0) + (line.fuel_surcharge ?? 0) + extraTotal(line.extra_charges);

// 12% road-freight GST ended on 22 September 2025; it only fits bills dated before that.
const twelveEnded = (billDate: string) => !billDate || billDate >= "2025-09-22";

type LineTerms = { shipment: Shipment | null; contract: Contract | null; rateRow: RateRow | null; fuelPercent: number | null; gstPercent: number };

function lineTerms(line: BillLineState, billDate: string, shipments: Shipment[], contracts: Record<string, Contract>): LineTerms {
  const shipment = shipments.find((item) => item.id === line.shipment_reference) ?? null;
  const contract = (shipment?.contract_id && contracts[shipment.contract_id]) || null;
  const rateRow = pickRateRow(
    contract?.rate_card.filter((row) => row.lane === (line.lane || shipment?.lane)) ?? [],
    slabWeight(shipment, contract, line.billed_weight_kg),
  );
  const revised = rateRow?.revised_on && billDate && billDate >= rateRow.revised_on ? rateRow.revised_fuel_surcharge_percent : null;
  const contractGst = rateRow?.gst_percent === 12 && twelveEnded(billDate) ? null : rateRow?.gst_percent;
  return {
    shipment,
    contract,
    rateRow,
    fuelPercent: rateRow ? revised ?? rateRow.fuel_surcharge_percent : null,
    gstPercent: contractGst ?? (twelveEnded(billDate) || line.lane.toUpperCase().endsWith("AIR") ? 18 : 12),
  };
}

/** The line as its contract, or the rate typed in, prices it. */
function calculateLine(line: BillLineState, { shipment, contract, rateRow, fuelPercent, gstPercent }: LineTerms): BillLineState {
  const weight = line.billed_weight_kg ?? 0;
  let base = line.base_charge;
  let rate = line.rate_per_kg;
  if (rateRow) {
    if (line.billing_unit === "FTL" && rateRow.rate_per_unit) {
      const trucks = rateRow.unit_capacity_kg ? Math.max(1, Math.ceil(weight / rateRow.unit_capacity_kg)) : 1;
      base = Math.max(rateRow.rate_per_unit * trucks, rateRow.min_charge ?? 0);
    } else {
      rate = rate ?? rateRow.rate_per_kg ?? rateRow.alternate_rate_per_kg ?? null;
      if (rate) base = Math.max(weight * rate, rateRow.min_charge ?? 0);
    }
  } else if (rate) {
    base = weight * rate;
  }
  const baseValue = round(base ?? 0);
  return {
    ...line,
    rate_per_kg: rate,
    base_charge: baseValue,
    fuel_surcharge: fuelPercent != null ? round((baseValue * fuelPercent) / 100) : line.fuel_surcharge ?? 0,
    extra_charges: line.extra_charges.length ? line.extra_charges : payableExtras(contract, shipment),
    gst_percent: gstPercent,
  };
}

function withTotals(form: BillFormState): BillFormState {
  const standard = twelveEnded(form.bill_date) ? 18 : 12;
  const gst = round(form.lines.reduce((sum, line) => sum + (lineAmount(line) * (line.gst_percent ?? standard)) / 100, 0));
  return { ...form, gst_amount: gst, total_amount: paise(form.lines.reduce((sum, line) => sum + lineAmount(line), 0) + gst) };
}

type BillFormProps = {
  value: BillFormState;
  onChange: (next: BillFormState) => void;
  errors?: BillFormErrors;
  /** Lock identity fields when editing an existing bill. */
  lockIdentity?: boolean;
};

export function BillForm({ value, onChange, errors: shownErrors = {}, lockIdentity = false }: BillFormProps) {
  const errors = stillWrong(shownErrors, value);
  const [carriers, setCarriers] = useState<Carrier[]>([]);
  const [shipments, setShipments] = useState<Shipment[]>([]);
  const [contracts, setContracts] = useState<Record<string, Contract>>({});
  const many = value.lines.length > 1;
  const [open, setOpen] = useState<number | null>(value.lines.length > 1 ? null : value.lines[0]?.key ?? null);

  const set = <K extends keyof BillFormState>(key: K, next: BillFormState[K]) => onChange({ ...value, [key]: next });

  useEffect(() => {
    api.carriers({ limit: 500, status: "active" }).then((page) => setCarriers(page.items)).catch(() => setCarriers([]));
  }, []);

  useEffect(() => {
    if (!value.carrier_id) {
      setShipments([]);
      return;
    }
    api.shipments({ carrier_id: value.carrier_id, limit: 500 }).then((page) => setShipments(page.items)).catch(() => setShipments([]));
  }, [value.carrier_id]);

  // Each contract named by a line's shipment is read once.
  const needed = useMemo(() => {
    const named = new Set(value.lines.map((line) => line.shipment_reference));
    return [...new Set(shipments.filter((item) => named.has(item.id)).map((item) => item.contract_id))].filter((id): id is string => Boolean(id)).join("|");
  }, [value.lines, shipments]);
  useEffect(() => {
    for (const id of needed ? needed.split("|") : []) {
      if (!contracts[id]) api.contract(id).then((contract) => setContracts((current) => ({ ...current, [id]: contract }))).catch(() => undefined);
    }
  }, [needed]);

  // Show the first line that needs fixing.
  useEffect(() => {
    const bad = value.lines.find((line) => errors.lines?.[line.key]);
    if (bad && !(open != null && errors.lines?.[open])) setOpen(bad.key);
  }, [shownErrors.lines]);

  function chooseCarrier(id: string) {
    const carrier = carriers.find((item) => item.id === id);
    onChange({ ...value, carrier_id: id, carrier_name: carrier?.name ?? value.carrier_name, lines: value.lines.map((line) => ({ ...line, shipment_reference: "" })) });
  }

  const setLine = (key: number, next: BillLineState) => set("lines", value.lines.map((line) => (line.key === key ? next : line)));
  const priced = (line: BillLineState) => calculateLine(line, lineTerms(line, value.bill_date, shipments, contracts));

  function addLine() {
    const line = { ...emptyLine(), lane: value.lines[value.lines.length - 1]?.lane ?? "" };
    set("lines", [...value.lines, line]);
    setOpen(line.key);
  }

  function removeLine(key: number) {
    const lines = value.lines.filter((line) => line.key !== key);
    set("lines", lines);
    if (lines.length === 1) setOpen(lines[0].key);
  }

  const beforeGst = value.lines.reduce((sum, line) => sum + lineAmount(line), 0);
  const componentSum = beforeGst + (value.gst_amount ?? 0);
  const totalGap = value.total_amount != null ? value.total_amount - componentSum : 0;

  return (
    <div className="grid min-w-0 grid-cols-1 gap-6">
      <fieldset className="grid min-w-0 grid-cols-1 gap-4">
        <legend className="mb-1 text-sm font-semibold">Carrier and invoice</legend>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <Select label="Carrier" value={value.carrier_id} onChange={(event) => chooseCarrier(event.target.value)} disabled={lockIdentity} hint={carriers.length ? undefined : "Add carriers under Master data to pick them here."}>
            <option value="">Not in master data</option>
            {carriers.map((carrier) => <option key={carrier.id} value={carrier.id}>{carrier.name} ({carrier.carrier_code})</option>)}
          </Select>
          <Input label="Carrier name on invoice" required value={value.carrier_name} onChange={(event) => set("carrier_name", event.target.value)} error={errors.carrier_name} />
          <Input label="Bill number" required value={value.bill_number} onChange={(event) => set("bill_number", event.target.value)} error={errors.bill_number} disabled={lockIdentity} placeholder="KRW/26-27/00412" />
          <Input label="Bill date" required type="date" value={value.bill_date} onChange={(event) => set("bill_date", event.target.value)} error={errors.bill_date} className="dark:[color-scheme:dark]" />
        </div>
      </fieldset>

      <section className="grid min-w-0 grid-cols-1 gap-3" aria-label="Lorry receipts">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 className="text-sm font-semibold">{many ? `${value.lines.length} lorry receipts` : "Lorry receipt and charges"}</h3>
          {many ? <Button size="sm" variant="secondary" icon={<Calculator className="h-3.5 w-3.5" />} onClick={() => onChange(withTotals({ ...value, lines: value.lines.map(priced) }))}>Calculate every line</Button> : null}
        </div>
        {value.lines.map((line, index) => {
          const fields = (
            <LineFields
              value={line}
              onChange={(next) => setLine(line.key, next)}
              onCalculate={() => onChange(withTotals({ ...value, lines: value.lines.map((item) => (item.key === line.key ? priced(item) : item)) }))}
              terms={lineTerms(line, value.bill_date, shipments, contracts)}
              shipments={shipments}
              errors={errors.lines?.[line.key]}
            />
          );
          const box = "rounded-2xl border border-slate-200 bg-slate-50/70 dark:border-white/10 dark:bg-white/[0.03]";
          if (!many) return <div key={line.key} className={`${box} p-4`}>{fields}</div>;
          const expanded = open === line.key;
          return (
            <div key={line.key} className={`${box} ${errors.lines?.[line.key] ? "border-rose-300 dark:border-rose-400/40" : ""}`}>
              <div className="flex items-center gap-2 p-2">
                <button type="button" aria-expanded={expanded} onClick={() => setOpen(expanded ? null : line.key)} className={`flex min-w-0 flex-1 items-center gap-3 rounded-xl px-2 py-2 text-left text-sm ${focusRing}`}>
                  <ChevronDown className={`h-4 w-4 shrink-0 text-slate-400 transition-transform motion-reduce:transition-none ${expanded ? "" : "-rotate-90"}`} />
                  <span className="shrink-0 tabular-nums text-slate-400">{index + 1}</span>
                  <span className="min-w-0 flex-1 truncate font-medium">{line.lr_number || line.shipment_reference || "New lorry receipt"}<span className="ml-2 font-normal text-slate-500 dark:text-zinc-400">{[line.lane, line.billed_weight_kg ? formatNumber(line.billed_weight_kg, " kg") : null].filter(Boolean).join(" · ")}</span></span>
                  <span className="shrink-0 font-semibold tabular-nums">{formatCurrency(lineAmount(line), true)}</span>
                </button>
                <Button size="icon" variant="ghost" aria-label={`Remove line ${index + 1}`} onClick={() => removeLine(line.key)}><Trash2 className="h-4 w-4" /></Button>
              </div>
              {expanded ? <div className="border-t border-slate-200 p-4 dark:border-white/10">{fields}</div> : null}
            </div>
          );
        })}
        <Button variant="secondary" size="sm" className="justify-self-start" disabled={value.lines.length >= MAX_LINES} icon={<Plus className="h-3.5 w-3.5" />} onClick={addLine}>Add another lorry receipt</Button>
      </section>

      <fieldset className="grid min-w-0 grid-cols-1 gap-4">
        <legend className="mb-1 text-sm font-semibold">Invoice total</legend>
        <div className="grid grid-cols-1 items-start gap-4 sm:grid-cols-3">
          <div>
            <p className="text-sm font-medium text-slate-700 dark:text-zinc-200">Before GST</p>
            <p className="mt-3 text-sm font-semibold tabular-nums">{formatCurrency(beforeGst, true)}</p>
          </div>
          <NumberInput label="GST (₹)" required min="0" step="0.01" value={value.gst_amount} onValueChange={(next) => set("gst_amount", next)} error={errors.gst_amount} />
          <NumberInput label="Invoice total (₹)" required min="0" step="0.01" value={value.total_amount} onValueChange={(next) => set("total_amount", next)} error={errors.total_amount} />
        </div>
        <Button size="sm" variant="ghost" className="justify-self-start" onClick={() => set("total_amount", paise(componentSum))}>Use sum of charges</Button>
        {value.total_amount != null && Math.abs(totalGap) > 1 ? (
          <p className="text-xs text-amber-700 dark:text-amber-300">
            Total differs from the charges above plus GST ({formatCurrency(componentSum, true)}) by {formatCurrency(totalGap, true)}. The audit will flag this unless it matches what the carrier billed.
          </p>
        ) : null}
      </fieldset>
    </div>
  );
}

type LineFieldsProps = {
  value: BillLineState;
  onChange: (next: BillLineState) => void;
  onCalculate: () => void;
  terms: LineTerms;
  shipments: Shipment[];
  errors?: LineErrors;
};

function LineFields({ value, onChange, onCalculate, terms, shipments, errors = {} }: LineFieldsProps) {
  const { contract, rateRow, fuelPercent, gstPercent } = terms;
  const set = <K extends keyof BillLineState>(key: K, next: BillLineState[K]) => onChange({ ...value, [key]: next });
  const setExtra = (index: number, patch: Partial<ExtraDraft>) =>
    set("extra_charges", value.extra_charges.map((extra, i) => (i === index ? { ...extra, ...patch } : extra)));

  function chooseShipment(id: string) {
    const picked = shipments.find((item) => item.id === id);
    if (!picked) return set("shipment_reference", id);
    const unbilled = Math.max(0, (picked.delivered_weight_kg || picked.total_weight_kg || 0) - (picked.billed_weight_kg || 0));
    onChange({
      ...value,
      shipment_reference: picked.id,
      lane: picked.lane,
      billed_weight_kg: value.billed_weight_kg ?? (unbilled || picked.total_weight_kg || null),
    });
  }

  return (
    <div className="grid min-w-0 grid-cols-1 gap-4">
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        {shipments.length ? (
          <Select label="Shipment" value={value.shipment_reference} onChange={(event) => chooseShipment(event.target.value)} hint="Selecting a shipment fills the lane and unbilled weight.">
            <option value="">No shipment reference</option>
            {value.shipment_reference && !shipments.some((item) => item.id === value.shipment_reference) ? <option value={value.shipment_reference}>{value.shipment_reference}</option> : null}
            {shipments.map((item) => (
              <option key={item.id} value={item.id}>
                {item.id} · {item.lane} · {formatNumber(item.total_weight_kg, " kg")}
              </option>
            ))}
          </Select>
        ) : (
          <Input label="Shipment" value={value.shipment_reference} onChange={(event) => set("shipment_reference", event.target.value)} />
        )}
        <Input label="Lane" required value={value.lane} onChange={(event) => set("lane", event.target.value.toUpperCase())} error={errors.lane} placeholder="DEL-BOM" />
        <Input label="LR number" maxLength={60} value={value.lr_number} onChange={(event) => set("lr_number", event.target.value)} hint="As printed by the carrier." />
        <Input label="Vehicle number" maxLength={20} value={value.vehicle_number} onChange={(event) => set("vehicle_number", event.target.value.toUpperCase())} placeholder="MH12AB1234" />
      </div>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <p className="flex max-w-xl items-start gap-2 text-xs text-slate-500 dark:text-zinc-400">
          <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          {rateRow
            ? `Contract ${contract?.id}: ${rateRow.unit === "FTL" ? `${formatCurrency(rateRow.rate_per_unit)} per truck` : `${formatCurrency(rateRow.rate_per_kg, true)}/kg${weightRange(rateRow) ? ` for ${weightRange(rateRow)}` : ""}`}, min ${formatCurrency(rateRow.min_charge)}, fuel ${fuelPercent}%, GST ${gstPercent}%. Values remain editable: enter what the carrier actually billed.`
            : "Enter the charges as the carrier billed them, before GST."}
        </p>
        <Button size="sm" variant="secondary" icon={<Calculator className="h-3.5 w-3.5" />} onClick={onCalculate}>
          {rateRow ? "Calculate from contract" : "Calculate from rate"}
        </Button>
      </div>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <Select label="Billing unit" value={value.billing_unit} onChange={(event) => set("billing_unit", event.target.value as "kg" | "FTL")}>
          <option value="kg">Per kg</option>
          <option value="FTL">Full truckload (FTL)</option>
        </Select>
        <NumberInput label="Billed weight (kg)" required min="0" step="any" value={value.billed_weight_kg} onValueChange={(next) => set("billed_weight_kg", next)} error={errors.billed_weight_kg} />
        <NumberInput label="Rate per kg (₹)" min="0" step="0.01" value={value.rate_per_kg} onValueChange={(next) => set("rate_per_kg", next)} error={errors.rate_per_kg} hint={value.billing_unit === "FTL" ? "Optional for FTL" : undefined} />
        <NumberInput label="Base charge (₹)" required min="0" step="0.01" value={value.base_charge} onValueChange={(next) => set("base_charge", next)} error={errors.base_charge} />
        <NumberInput label="Fuel surcharge (₹)" required min="0" step="0.01" value={value.fuel_surcharge} onValueChange={(next) => set("fuel_surcharge", next)} error={errors.fuel_surcharge} />
      </div>
      <div className="grid gap-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-xs text-slate-500 dark:text-zinc-400">Pickup, loading, detention or other extra charges, before GST.</p>
          <Button size="sm" variant="secondary" icon={<Plus className="h-3.5 w-3.5" />} onClick={() => set("extra_charges", [...value.extra_charges, { type: "pickup", amount: null }])}>Add extra charge</Button>
        </div>
        {value.extra_charges.map((extra, index) => (
          <div key={index} className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] items-end gap-3">
            <Select label="Extra charge" value={extra.type} onChange={(event) => setExtra(index, { type: event.target.value as ExtraDraft["type"] })}>
              {Object.entries(EXTRA_LABELS).map(([type, label]) => <option key={type} value={type}>{label}</option>)}
            </Select>
            <NumberInput label="Amount (₹)" required min="0" step="0.01" value={extra.amount} onValueChange={(amount) => setExtra(index, { amount })} />
            <Button size="icon" variant="ghost" aria-label={`Remove ${EXTRA_LABELS[extra.type]} charge`} onClick={() => set("extra_charges", value.extra_charges.filter((_, i) => i !== index))}><X className="h-4 w-4" /></Button>
          </div>
        ))}
        {errors.extra_charges ? <p className="text-xs text-rose-600 dark:text-rose-300">{errors.extra_charges}</p> : null}
      </div>
    </div>
  );
}
