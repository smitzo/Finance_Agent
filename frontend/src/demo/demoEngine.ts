/**
 * The landing page's sample audit. Seven invoices from four carriers are
 * checked in the browser against sample contracts and proof of delivery, with
 * the same checks and the same routing the product uses: a duplicate is
 * rejected, overbilled weight is disputed, any other error is held for a
 * reviewer and a clean invoice is approved. Every finding is computed from the
 * data below; nothing is sent to the API.
 */

export type DemoOutcome = "approved" | "held" | "disputed" | "rejected";

export type DemoCheck = {
  label: string;
  ok: boolean;
  detail: string;
  /** Rupees this problem would have overpaid, fuel surcharge and GST included. */
  impact?: number;
};

export type DemoResult = {
  invoice: DemoInvoice;
  checks: DemoCheck[];
  outcome: DemoOutcome;
  /** One line for the results table. */
  headline: string;
  /** Rupees stopped before payment: the overcharge, or the whole invoice when rejected. */
  impact: number;
  usedAi: boolean;
};

type DemoContract = {
  name: string;
  ratePerKg: number;
  fuelPercent: number;
  gstPercent: number;
};

export type DemoInvoice = {
  number: string;
  carrier: string;
  lane: string;
  billedKg: number;
  ratePerKg: number;
  base: number;
  fuel: number;
  gst: number;
  total: number;
  /** Weight on the signed proof of delivery. */
  deliveredKg: number;
  contracts: DemoContract[];
  /** Service the shipment was booked under; tells overlapping contracts apart. */
  bookedService?: string;
  /** An earlier invoice with the same carrier bill number. */
  alreadyPaid?: { number: string; date: string };
};

const round2 = (value: number) => Math.round(value * 100) / 100;

/** An invoice whose charges are computed correctly from the billed rate and percentages. */
function invoice(
  fields: Omit<DemoInvoice, "base" | "fuel" | "gst" | "total">,
  fuelPercent: number,
  gstPercent: number,
  overrides: Partial<Pick<DemoInvoice, "total">> = {},
): DemoInvoice {
  const base = round2(fields.billedKg * fields.ratePerKg);
  const fuel = round2((base * fuelPercent) / 100);
  const gst = round2(((base + fuel) * gstPercent) / 100);
  return { ...fields, base, fuel, gst, total: round2(base + fuel + gst), ...overrides };
}

const atlasRoad: DemoContract = { name: "Atlas Freight · Road 2026", ratePerKg: 15, fuelPercent: 8, gstPercent: 12 };
const atlasNorth: DemoContract = { name: "Atlas Freight · North India 2026", ratePerKg: 11, fuelPercent: 8, gstPercent: 12 };
const meridianStandard: DemoContract = { name: "Meridian Transport · Standard", ratePerKg: 11.2, fuelPercent: 8, gstPercent: 12 };
const meridianExpress: DemoContract = { name: "Meridian Transport · Express", ratePerKg: 13.5, fuelPercent: 8, gstPercent: 12 };
const northline: DemoContract = { name: "Northline Logistics · South 2026", ratePerKg: 12, fuelPercent: 8, gstPercent: 12 };
const skyline: DemoContract = { name: "Skyline Cargo · Road 2026", ratePerKg: 12.8, fuelPercent: 8, gstPercent: 12 };

export const demoInvoices: DemoInvoice[] = [
  invoice({ number: "ATF/26-27/0418", carrier: "Atlas Freight", lane: "Delhi → Bengaluru", billedKg: 850, ratePerKg: 15, deliveredKg: 850, contracts: [atlasRoad] }, 8, 12),
  invoice({ number: "MRT/26-27/1092", carrier: "Meridian Transport", lane: "Mumbai → Pune", billedKg: 1200, ratePerKg: 13.5, deliveredKg: 1200, contracts: [meridianStandard, meridianExpress], bookedService: "Express" }, 8, 12),
  invoice({ number: "NLL/26-27/0377", carrier: "Northline Logistics", lane: "Bengaluru → Hyderabad", billedKg: 1150, ratePerKg: 12, deliveredKg: 890, contracts: [northline] }, 8, 12),
  invoice({ number: "SKC/26-27/0561", carrier: "Skyline Cargo", lane: "Chennai → Bengaluru", billedKg: 900, ratePerKg: 14.2, deliveredKg: 900, contracts: [skyline] }, 8, 12),
  invoice({ number: "ATF/26-27/0433", carrier: "Atlas Freight", lane: "Delhi → Jaipur", billedKg: 1400, ratePerKg: 11, deliveredKg: 1400, contracts: [atlasNorth] }, 8, 18),
  invoice({ number: "MRT/26-27/1107", carrier: "Meridian Transport", lane: "Mumbai → Ahmedabad", billedKg: 1000, ratePerKg: 11.2, deliveredKg: 1000, contracts: [meridianStandard] }, 8, 12, { total: 14547.52 }),
  invoice({ number: "NLL/26-27/0311", carrier: "Northline Logistics", lane: "Bengaluru → Hyderabad", billedKg: 600, ratePerKg: 12, deliveredKg: 600, contracts: [northline], alreadyPaid: { number: "NLL/26-27/0311", date: "14 Aug" } }, 8, 12),
];

const inr = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });
const inrExact = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 });
export const rupees = (value: number) => inr.format(value);
const exact = (value: number) => inrExact.format(value);
const kg = (value: number) => `${value.toLocaleString("en-IN")} kg`;

/** A rupee or 0.25%, whichever is larger, covers rounding on the carrier's side. */
const close = (actual: number, expected: number) => Math.abs(actual - expected) <= Math.max(1, Math.abs(expected) * 0.0025);

export function auditInvoice(inv: DemoInvoice): DemoResult {
  const checks: DemoCheck[] = [];
  // Overlapping contracts are the one place AI helps: it chooses between them
  // using the booking, never the billed rate. Amounts are checked by rules.
  const usedAi = inv.contracts.length > 1;
  const contract = usedAi
    ? inv.contracts.find((item) => inv.bookedService && item.name.endsWith(inv.bookedService)) ?? inv.contracts[0]
    : inv.contracts[0];
  const grossUp = (1 + contract.fuelPercent / 100) * (1 + contract.gstPercent / 100);

  checks.push(inv.alreadyPaid
    ? { label: "Duplicate", ok: false, detail: `Bill number already paid on ${inv.alreadyPaid.date}; this is a resubmission.`, impact: inv.total }
    : { label: "Duplicate", ok: true, detail: "Bill number not seen before." });

  checks.push({
    label: "Contract",
    ok: true,
    detail: usedAi
      ? `${inv.contracts.length} contracts cover this lane. AI picked ${contract.name} because the shipment was booked ${inv.bookedService?.toLowerCase()}.`
      : `Matched to ${contract.name}.`,
  });

  const rateOver = round2(inv.ratePerKg - contract.ratePerKg);
  checks.push(rateOver > 0.005
    ? { label: "Rate", ok: false, detail: `${exact(inv.ratePerKg)}/kg billed; the contract rate is ${exact(contract.ratePerKg)}/kg.`, impact: round2(rateOver * inv.billedKg * grossUp) }
    : { label: "Rate", ok: true, detail: `${exact(inv.ratePerKg)}/kg matches the contract.` });

  const excessKg = inv.billedKg - inv.deliveredKg;
  checks.push(excessKg > inv.deliveredKg * 0.02
    ? { label: "Weight", ok: false, detail: `${kg(inv.billedKg)} billed; proof of delivery shows ${kg(inv.deliveredKg)}.`, impact: round2(excessKg * contract.ratePerKg * grossUp) }
    : { label: "Weight", ok: true, detail: `${kg(inv.billedKg)} agrees with proof of delivery.` });

  const expectedFuel = round2((inv.base * contract.fuelPercent) / 100);
  checks.push(close(inv.fuel, expectedFuel)
    ? { label: "Fuel surcharge", ok: true, detail: `${contract.fuelPercent}% as contracted.` }
    : { label: "Fuel surcharge", ok: false, detail: `${exact(inv.fuel)} billed; ${contract.fuelPercent}% is ${exact(expectedFuel)}.`, impact: round2((inv.fuel - expectedFuel) * (1 + contract.gstPercent / 100)) });

  const taxable = inv.base + inv.fuel;
  const expectedGst = round2((taxable * contract.gstPercent) / 100);
  const billedGstPercent = Math.round((inv.gst / taxable) * 1000) / 10;
  checks.push(close(inv.gst, expectedGst)
    ? { label: "GST", ok: true, detail: `${contract.gstPercent}% as contracted.` }
    : { label: "GST", ok: false, detail: `${billedGstPercent}% charged on a ${contract.gstPercent}% contract.`, impact: round2(inv.gst - expectedGst) });

  const sum = round2(inv.base + inv.fuel + inv.gst);
  checks.push(close(inv.total, sum)
    ? { label: "Total", ok: true, detail: "Base, fuel surcharge and GST add up to the total." }
    : { label: "Total", ok: false, detail: `${exact(inv.total)} invoiced; the lines add up to ${exact(sum)}.`, impact: round2(inv.total - sum) });

  const problems = checks.filter((check) => !check.ok);
  const outcome: DemoOutcome = inv.alreadyPaid ? "rejected"
    : problems.some((check) => check.label === "Weight") ? "disputed"
      : problems.length ? "held" : "approved";
  // A rejected invoice stops in full; otherwise the overcharges add up.
  const impact = outcome === "rejected" ? inv.total : round2(problems.reduce((total, check) => total + (check.impact ?? 0), 0));

  const headlines: Record<string, string> = {
    Duplicate: "Already paid",
    Rate: "Rate above contract",
    Weight: `${kg(excessKg)} not delivered`,
    "Fuel surcharge": "Fuel surcharge above contract",
    GST: `GST at ${billedGstPercent}%, contract says ${contract.gstPercent}%`,
    Total: "Total doesn't add up",
  };
  const headline = problems.length
    ? headlines[problems[0].label]
    : usedAi ? "Clean, after AI picked the contract" : "Clean";

  return { invoice: inv, checks, outcome, headline, impact, usedAi };
}

export type DemoSummary = {
  billed: number;
  approved: { count: number; value: number };
  heldBack: { count: number; value: number };
  stopped: number;
};

export function summarize(results: DemoResult[]): DemoSummary {
  const approved = results.filter((item) => item.outcome === "approved");
  const heldBack = results.filter((item) => item.outcome !== "approved");
  const sum = (items: DemoResult[], pick: (item: DemoResult) => number) => round2(items.reduce((total, item) => total + pick(item), 0));
  return {
    billed: sum(results, (item) => item.invoice.total),
    approved: { count: approved.length, value: sum(approved, (item) => item.invoice.total) },
    heldBack: { count: heldBack.length, value: sum(heldBack, (item) => item.invoice.total) },
    stopped: sum(heldBack, (item) => item.impact),
  };
}
