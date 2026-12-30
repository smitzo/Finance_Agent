import { Calculator, Info, Plus, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Button } from "../../components/ui/Button";
import { Input, NumberInput, Select } from "../../components/ui/Input";
import { api } from "../../lib/api";
import { EXTRA_LABELS, extraTotal, payableExtras } from "../../lib/extraCharges";
import { formatCurrency, formatNumber, todayIso } from "../../lib/format";
import { pickRateRow, slabWeight, weightRange } from "../../lib/rates";
import type { BillInput, Carrier, Contract, ExtraCharge, RateRow, Shipment } from "../../types";

type ExtraDraft = { type: ExtraCharge["type"]; amount: number | null };

export type BillFormState = {
  carrier_id: string;
  carrier_name: string;
  bill_number: string;
  bill_date: string;
  shipment_reference: string;
  lane: string;
  billing_unit: "kg" | "FTL";
  billed_weight_kg: number | null;
  rate_per_kg: number | null;
  base_charge: number | null;
  fuel_surcharge: number | null;
  extra_charges: ExtraDraft[];
  gst_amount: number | null;
  total_amount: number | null;
};

export const emptyBillForm = (): BillFormState => ({
  carrier_id: "",
  carrier_name: "",
  bill_number: "",
  bill_date: todayIso(),
  shipment_reference: "",
  lane: "",
  billing_unit: "kg",
  billed_weight_kg: null,
  rate_per_kg: null,
  base_charge: null,
  fuel_surcharge: null,
  extra_charges: [],
  gst_amount: null,
  total_amount: null,
});

export function billFormFrom(bill: Partial<BillInput> & { billing_unit?: string | null }): BillFormState {
  return {
    carrier_id: bill.carrier_id ?? "",
    carrier_name: bill.carrier_name ?? "",
    bill_number: bill.bill_number ?? "",
    bill_date: bill.bill_date ?? todayIso(),
    shipment_reference: bill.shipment_reference ?? "",
    lane: bill.lane ?? "",
    billing_unit: bill.billing_unit === "FTL" ? "FTL" : "kg",
    billed_weight_kg: bill.billed_weight_kg ?? null,
    rate_per_kg: bill.rate_per_kg ?? null,
    base_charge: bill.base_charge ?? null,
    fuel_surcharge: bill.fuel_surcharge ?? null,
    extra_charges: bill.extra_charges ?? [],
    gst_amount: bill.gst_amount ?? null,
    total_amount: bill.total_amount ?? null,
  };
}

export type BillFormErrors = Partial<Record<keyof BillFormState, string>>;

export function validateBillForm(form: BillFormState): BillFormErrors {
  const errors: BillFormErrors = {};
  if (!form.carrier_name.trim()) errors.carrier_name = "Carrier name is required.";
  if (!form.bill_number.trim()) errors.bill_number = "Bill number is required.";
  if (!form.bill_date) errors.bill_date = "Bill date is required.";
  if (form.lane.trim().length < 3) errors.lane = "Lane is required (e.g. DEL-BOM).";
  if (!form.billed_weight_kg || form.billed_weight_kg <= 0) errors.billed_weight_kg = "Weight must be above zero.";
  if (form.billing_unit === "kg" && (!form.rate_per_kg || form.rate_per_kg <= 0)) errors.rate_per_kg = "Per-kg bills need a rate.";
  if (form.base_charge == null || form.base_charge < 0) errors.base_charge = "Required.";
  if (form.fuel_surcharge == null || form.fuel_surcharge < 0) errors.fuel_surcharge = "Required (0 if none).";
  if (form.extra_charges.some((extra) => !extra.amount || extra.amount <= 0)) errors.extra_charges = "Give each extra charge an amount, or remove it.";
  if (form.gst_amount == null || form.gst_amount < 0) errors.gst_amount = "Required (0 under reverse charge).";
  if (!form.total_amount || form.total_amount <= 0) errors.total_amount = "Total must be above zero.";
  return errors;
}

export function toBillInput(form: BillFormState): BillInput {
  return {
    carrier_id: form.carrier_id || null,
    carrier_name: form.carrier_name.trim(),
    bill_number: form.bill_number.trim(),
    bill_date: form.bill_date,
    shipment_reference: form.shipment_reference.trim() || null,
    lane: form.lane.trim().toUpperCase(),
    billing_unit: form.billing_unit,
    billed_weight_kg: form.billed_weight_kg ?? 0,
    rate_per_kg: form.billing_unit === "FTL" ? form.rate_per_kg || null : form.rate_per_kg,
    base_charge: form.base_charge ?? 0,
    fuel_surcharge: form.fuel_surcharge ?? 0,
    extra_charges: form.extra_charges.map(({ type, amount }) => ({ type, amount: amount ?? 0 })),
    gst_amount: form.gst_amount ?? 0,
    total_amount: form.total_amount ?? 0,
  };
}

const round = (value: number) => Math.round(value);

type BillFormProps = {
  value: BillFormState;
  onChange: (next: BillFormState) => void;
  errors?: BillFormErrors;
  /** Lock identity fields when editing an existing bill. */
  lockIdentity?: boolean;
};

export function BillForm({ value, onChange, errors = {}, lockIdentity = false }: BillFormProps) {
  const [carriers, setCarriers] = useState<Carrier[]>([]);
  const [shipments, setShipments] = useState<Shipment[]>([]);
  const [contract, setContract] = useState<Contract | null>(null);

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

  const shipment = shipments.find((item) => item.id === value.shipment_reference) ?? null;

  useEffect(() => {
    if (!shipment?.contract_id) {
      setContract(null);
      return;
    }
    api.contract(shipment.contract_id).then(setContract).catch(() => setContract(null));
  }, [shipment?.contract_id]);

  const rateRow: RateRow | null = useMemo(
    () => pickRateRow(
      contract?.rate_card.filter((row) => row.lane === (value.lane || shipment?.lane)) ?? [],
      slabWeight(shipment, contract, value.billed_weight_kg),
    ),
    [contract, value.lane, value.billed_weight_kg, shipment],
  );

  function chooseCarrier(id: string) {
    const carrier = carriers.find((item) => item.id === id);
    onChange({ ...value, carrier_id: id, carrier_name: carrier?.name ?? value.carrier_name, shipment_reference: "" });
  }

  function chooseShipment(id: string) {
    const picked = shipments.find((item) => item.id === id);
    if (!picked) {
      onChange({ ...value, shipment_reference: id });
      return;
    }
    const unbilled = Math.max(0, (picked.delivered_weight_kg || picked.total_weight_kg || 0) - (picked.billed_weight_kg || 0));
    onChange({
      ...value,
      shipment_reference: picked.id,
      lane: picked.lane,
      billed_weight_kg: value.billed_weight_kg ?? (unbilled || picked.total_weight_kg || null),
    });
  }

  const fscPercent = (() => {
    if (!rateRow) return null;
    if (rateRow.revised_on && value.bill_date && value.bill_date >= rateRow.revised_on && rateRow.revised_fuel_surcharge_percent != null) {
      return rateRow.revised_fuel_surcharge_percent;
    }
    return rateRow.fuel_surcharge_percent;
  })();
  // 12% road-freight GST ended on 22 September 2025; it only fits bills dated before that.
  const twelveEnded = !value.bill_date || value.bill_date >= "2025-09-22";
  const contractGst = rateRow?.gst_percent === 12 && twelveEnded ? null : rateRow?.gst_percent;
  const gstPercent = contractGst ?? (twelveEnded || value.lane.toUpperCase().endsWith("AIR") ? 18 : 12);

  function calculate() {
    const weight = value.billed_weight_kg ?? 0;
    let base = value.base_charge;
    let rate = value.rate_per_kg;
    if (rateRow) {
      if (value.billing_unit === "FTL" && rateRow.rate_per_unit) {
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
    const fsc = fscPercent != null ? round((baseValue * fscPercent) / 100) : value.fuel_surcharge ?? 0;
    const extras = value.extra_charges.length ? value.extra_charges : payableExtras(contract, shipment);
    const beforeGst = baseValue + fsc + extraTotal(extras);
    const gst = round((beforeGst * gstPercent) / 100);
    onChange({ ...value, rate_per_kg: rate, base_charge: baseValue, fuel_surcharge: fsc, extra_charges: extras, gst_amount: gst, total_amount: beforeGst + gst });
  }

  const componentSum = (value.base_charge ?? 0) + (value.fuel_surcharge ?? 0) + extraTotal(value.extra_charges) + (value.gst_amount ?? 0);
  const setExtra = (index: number, patch: Partial<ExtraDraft>) =>
    set("extra_charges", value.extra_charges.map((extra, i) => (i === index ? { ...extra, ...patch } : extra)));
  const totalGap = value.total_amount != null ? value.total_amount - componentSum : 0;

  return (
    <div className="grid gap-6">
      <fieldset className="grid gap-4">
        <legend className="mb-1 text-sm font-semibold">Carrier and reference</legend>
        <div className="grid gap-4 sm:grid-cols-2">
          <Select label="Carrier" value={value.carrier_id} onChange={(event) => chooseCarrier(event.target.value)} disabled={lockIdentity} hint={carriers.length ? undefined : "Add carriers under Master data to pick them here."}>
            <option value="">Not in master data</option>
            {carriers.map((carrier) => <option key={carrier.id} value={carrier.id}>{carrier.name} ({carrier.carrier_code})</option>)}
          </Select>
          <Input label="Carrier name on invoice" required value={value.carrier_name} onChange={(event) => set("carrier_name", event.target.value)} error={errors.carrier_name} />
          <Input label="Bill number" required value={value.bill_number} onChange={(event) => set("bill_number", event.target.value)} error={errors.bill_number} disabled={lockIdentity} placeholder="KRW/25-26/00412" />
          <Input label="Bill date" required type="date" value={value.bill_date} onChange={(event) => set("bill_date", event.target.value)} error={errors.bill_date} className="dark:[color-scheme:dark]" />
          {shipments.length ? (
            <Select label="Shipment / LR reference" value={value.shipment_reference} onChange={(event) => chooseShipment(event.target.value)} hint="Selecting a shipment fills the lane and unbilled weight.">
              <option value="">No shipment reference</option>
              {shipments.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.id} · {item.lane} · {formatNumber(item.total_weight_kg, " kg")}
                </option>
              ))}
            </Select>
          ) : (
            <Input label="Shipment / LR reference" value={value.shipment_reference} onChange={(event) => set("shipment_reference", event.target.value)} />
          )}
          <Input label="Lane" required value={value.lane} onChange={(event) => set("lane", event.target.value.toUpperCase())} error={errors.lane} placeholder="DEL-BOM" />
        </div>
      </fieldset>

      <fieldset className="grid gap-4 rounded-2xl border border-slate-200 bg-slate-50/70 p-4 dark:border-white/10 dark:bg-white/[0.03]">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <legend className="text-sm font-semibold">Charges</legend>
          <Button size="sm" variant="secondary" icon={<Calculator className="h-3.5 w-3.5" />} onClick={calculate}>
            {rateRow ? "Calculate from contract" : "Calculate from rate"}
          </Button>
        </div>
        {rateRow ? (
          <p className="flex items-start gap-2 text-xs text-slate-500 dark:text-zinc-400">
            <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            Contract {contract?.id}: {rateRow.unit === "FTL" ? `${formatCurrency(rateRow.rate_per_unit)} per truck` : `${formatCurrency(rateRow.rate_per_kg, true)}/kg${weightRange(rateRow) ? ` for ${weightRange(rateRow)}` : ""}`}, min {formatCurrency(rateRow.min_charge)}, fuel {fscPercent}%, GST {gstPercent}%. Values remain editable — enter what the carrier actually billed.
          </p>
        ) : null}
        <div className="grid gap-4 sm:grid-cols-3">
          <Select label="Billing unit" value={value.billing_unit} onChange={(event) => set("billing_unit", event.target.value as "kg" | "FTL")}>
            <option value="kg">Per kg</option>
            <option value="FTL">Full truckload (FTL)</option>
          </Select>
          <NumberInput label="Billed weight (kg)" required min="0" step="any" value={value.billed_weight_kg} onValueChange={(next) => set("billed_weight_kg", next)} error={errors.billed_weight_kg} />
          <NumberInput label="Rate per kg (₹)" min="0" step="0.01" value={value.rate_per_kg} onValueChange={(next) => set("rate_per_kg", next)} error={errors.rate_per_kg} hint={value.billing_unit === "FTL" ? "Optional for FTL" : undefined} />
          <NumberInput label="Base charge (₹)" required min="0" step="0.01" value={value.base_charge} onValueChange={(next) => set("base_charge", next)} error={errors.base_charge} />
          <NumberInput label="Fuel surcharge (₹)" required min="0" step="0.01" value={value.fuel_surcharge} onValueChange={(next) => set("fuel_surcharge", next)} error={errors.fuel_surcharge} />
          <NumberInput label="GST (₹)" required min="0" step="0.01" value={value.gst_amount} onValueChange={(next) => set("gst_amount", next)} error={errors.gst_amount} />
        </div>
        <div className="grid gap-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-xs text-slate-500 dark:text-zinc-400">Pickup, loading, detention or other extra lines, before GST.</p>
            <Button size="sm" variant="secondary" icon={<Plus className="h-3.5 w-3.5" />} onClick={() => set("extra_charges", [...value.extra_charges, { type: "pickup", amount: null }])}>Add extra charge</Button>
          </div>
          {value.extra_charges.map((extra, index) => (
            <div key={index} className="grid grid-cols-[1fr_1fr_auto] items-end gap-3">
              <Select label="Extra charge" value={extra.type} onChange={(event) => setExtra(index, { type: event.target.value as ExtraDraft["type"] })}>
                {Object.entries(EXTRA_LABELS).map(([type, label]) => <option key={type} value={type}>{label}</option>)}
              </Select>
              <NumberInput label="Amount (₹)" required min="0" step="0.01" value={extra.amount} onValueChange={(amount) => setExtra(index, { amount })} />
              <Button size="icon" variant="ghost" aria-label={`Remove ${EXTRA_LABELS[extra.type]} charge`} onClick={() => set("extra_charges", value.extra_charges.filter((_, i) => i !== index))}><X className="h-4 w-4" /></Button>
            </div>
          ))}
          {errors.extra_charges ? <p className="text-xs text-rose-600 dark:text-rose-300">{errors.extra_charges}</p> : null}
        </div>
        <div className="grid items-end gap-4 sm:grid-cols-[1fr_auto]">
          <NumberInput label="Invoice total (₹)" required min="0" step="0.01" value={value.total_amount} onValueChange={(next) => set("total_amount", next)} error={errors.total_amount} />
          <Button size="md" variant="ghost" onClick={() => set("total_amount", round(componentSum * 100) / 100)}>Use sum of charges</Button>
        </div>
        {value.total_amount != null && Math.abs(totalGap) > 1 ? (
          <p className="text-xs text-amber-700 dark:text-amber-300">
            Total differs from the charges above plus GST ({formatCurrency(componentSum, true)}) by {formatCurrency(totalGap, true)}. The audit will flag this unless it matches what the carrier billed.
          </p>
        ) : null}
      </fieldset>
    </div>
  );
}
