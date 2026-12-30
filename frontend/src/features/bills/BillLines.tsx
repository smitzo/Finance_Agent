import { ChevronDown } from "lucide-react";
import { Fragment, useState } from "react";
import { Badge, type BadgeTone } from "../../components/ui/Badge";
import { focusRing } from "../../components/ui/Button";
import { Segmented } from "../../components/ui/Tabs";
import { EXTRA_LABELS } from "../../lib/extraCharges";
import { formatCurrency, formatNumber, humanize } from "../../lib/format";
import { href } from "../../lib/router";
import type { Amounts, Bill, BillLine, BillSummary, LineEvidence, LineOutcome, SettledCharge } from "../../types";

const OUTCOMES: Record<LineOutcome, { label: string; tone: BadgeTone }> = {
  pay: { label: "Pay", tone: "good" },
  pay_agreed: { label: "Pay agreed amount", tone: "warn" },
  hold: { label: "Hold", tone: "danger" },
  cannot_verify: { label: "Record missing", tone: "info" },
};

const CHARGE_LABELS: Record<string, string> = { ...EXTRA_LABELS, base: "Base charge", fuel: "Fuel surcharge", gst: "GST", difference: "Unexplained in total" };

const PLACES: Array<[keyof Amounts, string, string]> = [
  ["payable", "Payable", "text-emerald-700 dark:text-emerald-300"],
  ["disputed", "Above what was agreed", "text-amber-700 dark:text-amber-300"],
  ["held", "On hold", "text-rose-700 dark:text-rose-300"],
  ["unverified", "Record missing", "text-sky-700 dark:text-sky-300"],
];

/** What a bill covers, in a list: its lane and shipment, or how many lorry receipts. */
export function billScope(bill: BillSummary): string {
  if (bill.line_count > 1) return `${bill.line_count} lorry receipts${bill.lane ? ` · ${bill.lane}` : ""}`;
  return [bill.lane ?? "—", bill.shipment_reference].filter(Boolean).join(" · ");
}

function ChargeReasons({ charges }: { charges: SettledCharge[] }) {
  // One reason often settles a whole line; say it once.
  const reasons = new Map<string, SettledCharge[]>();
  for (const charge of charges) if (charge.reason) reasons.set(charge.reason, [...(reasons.get(charge.reason) ?? []), charge]);
  if (!reasons.size) return null;
  return (
    <ul className="grid gap-2 text-xs leading-5 text-slate-600 dark:text-zinc-300">
      {[...reasons].map(([reason, items]) => (
        <li key={reason}>
          <span className="font-semibold text-slate-900 dark:text-white">{items.map((item) => CHARGE_LABELS[item.type] ?? humanize(item.type)).join(", ")}: </span>
          {reason}
          {items[0].missing ? <span className="block text-sky-700 dark:text-sky-300">Needed: {items[0].missing}</span> : null}
        </li>
      ))}
    </ul>
  );
}

/** The bill's payable amount and where the rest went. */
export function SettlementSummary({ bill }: { bill: Bill }) {
  const settlement = bill.evidence?.settlement;
  if (!settlement) return <p className="text-sm text-slate-500 dark:text-zinc-400">Available after an audit. Re-audit an earlier invoice to see it.</p>;
  const charges = [...(bill.lines.length === 1 ? bill.lines[0].charges : []), ...settlement.charges];
  return (
    <div className="grid gap-3 text-sm">
      <dl className="grid gap-2">
        {PLACES.filter(([place]) => place === "payable" || settlement[place] > 0).map(([place, label, tone]) => (
          <div key={place} className={`flex justify-between gap-3 ${place === "payable" ? "font-semibold" : ""}`}>
            <dt className={place === "payable" ? "" : "text-slate-500 dark:text-zinc-400"}>{label}</dt>
            <dd className={`tabular-nums ${tone}`}>{formatCurrency(settlement[place], true)}</dd>
          </div>
        ))}
        <div className="flex justify-between gap-3 border-t border-slate-200 pt-2 dark:border-white/10"><dt className="text-slate-500 dark:text-zinc-400">Billed, with GST</dt><dd className="tabular-nums">{formatCurrency(bill.total_amount, true)}</dd></div>
      </dl>
      {bill.lines.length > 1 ? <p className="text-xs text-slate-500 dark:text-zinc-400">{settlement.lines_payable} of {bill.lines.length} lorry receipts are payable as billed.</p> : null}
      <ChargeReasons charges={charges} />
    </div>
  );
}

const billed = (line: BillLine) => (line.base_charge ?? 0) + (line.fuel_surcharge ?? 0) + line.extra_charges.reduce((sum, extra) => sum + extra.amount, 0);
const PAGE = 50;

/** Every lorry receipt of a bill with its result; a row opens to its charges and evidence. */
export function BillLinesTable({ bill }: { bill: Bill }) {
  const problems = bill.lines.filter((line) => line.outcome && line.outcome !== "pay");
  const [view, setView] = useState<"all" | "problems">(problems.length ? "problems" : "all");
  const [open, setOpen] = useState<number | null>(null);
  const [shown, setShown] = useState(PAGE);
  const rows = view === "problems" ? problems : bill.lines;
  const evidence = new Map((bill.evidence?.lines ?? []).map((item) => [item.line, item]));
  return (
    <div className="grid min-w-0 grid-cols-1 gap-3">
      {problems.length ? (
        <Segmented
          value={view}
          onChange={(next) => { setView(next as "all" | "problems"); setShown(PAGE); }}
          options={[{ id: "problems", label: `Not fully payable (${problems.length})` }, { id: "all", label: `All (${bill.lines.length})` }]}
        />
      ) : null}
      <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-white/10">
        <table className="w-full sm:min-w-[600px] text-left text-sm">
          <thead className="bg-slate-50 text-[11px] uppercase tracking-wide text-slate-500 dark:bg-white/[0.03] dark:text-zinc-400">
            <tr><th className="px-2 py-2 sm:px-3">Line</th><th className="px-2 py-2 sm:px-3">LR</th><th className="hidden px-2 py-2 sm:px-3 sm:table-cell">Lane</th><th className="hidden px-2 py-2 sm:px-3 text-right sm:table-cell">Weight</th><th className="hidden px-2 py-2 sm:px-3 text-right sm:table-cell">Billed</th><th className="px-2 py-2 sm:px-3 text-right">Payable</th><th className="hidden px-3 py-2 sm:table-cell">Result</th></tr>
          </thead>
          <tbody>
            {rows.slice(0, shown).map((line) => {
              const expanded = open === line.line_number;
              const outcome = line.outcome ? OUTCOMES[line.outcome] : null;
              const result = outcome ? <Badge tone={outcome.tone}>{outcome.label}</Badge> : <span className="text-xs font-normal text-slate-500 dark:text-zinc-400">Not audited</span>;
              return (
                <Fragment key={line.line_number}>
                  <tr className="border-t border-slate-100 dark:border-white/5">
                    <td className="px-2 py-2 sm:px-3">
                      <button type="button" aria-expanded={expanded} aria-label={`Line ${line.line_number} details`} onClick={() => setOpen(expanded ? null : line.line_number)} className={`flex items-center gap-1.5 rounded-md py-1 tabular-nums text-slate-500 ${focusRing}`}>
                        <ChevronDown className={`h-3.5 w-3.5 transition-transform motion-reduce:transition-none ${expanded ? "" : "-rotate-90"}`} />{line.line_number}
                      </button>
                    </td>
                    <td className="px-2 py-2 sm:px-3"><span className="font-medium">{line.lr_number ?? line.shipment_reference ?? "—"}</span>{line.vehicle_number ? <span className="block text-xs text-slate-500 dark:text-zinc-400">{line.vehicle_number}</span> : null}<span className="block text-xs text-slate-500 dark:text-zinc-400 sm:hidden">{line.lane ?? "—"}</span></td>
                    <td className="hidden whitespace-nowrap px-2 py-2 sm:px-3 sm:table-cell">{line.lane ?? "—"}</td>
                    <td className="hidden whitespace-nowrap px-2 py-2 sm:px-3 text-right tabular-nums sm:table-cell">{formatNumber(line.billed_weight_kg, " kg")}</td>
                    <td className="hidden px-2 py-2 sm:px-3 text-right tabular-nums sm:table-cell">{formatCurrency(billed(line), true)}</td>
                    <td className="px-2 py-2 sm:px-3 text-right font-semibold tabular-nums">{formatCurrency(line.payable_amount, true)}{line.payable_amount != null && line.payable_amount !== billed(line) ? <span className="block text-xs font-normal text-slate-500 dark:text-zinc-400 sm:hidden">of {formatCurrency(billed(line), true)}</span> : null}<span className="mt-1 block sm:hidden">{result}</span></td>
                    <td className="hidden px-2 py-2 sm:table-cell sm:px-3">{result}</td>
                  </tr>
                  {expanded ? (
                    <tr className="bg-slate-50/60 dark:bg-white/[0.02]"><td colSpan={7} className="px-3 py-4 sm:px-4"><LineDetail line={line} evidence={evidence.get(line.line_number)} /></td></tr>
                  ) : null}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-slate-500 dark:text-zinc-400">
        Amounts are before GST.{" "}
        {rows.length > shown ? <button type="button" onClick={() => setShown((value) => value + PAGE)} className={`rounded font-semibold text-emerald-700 hover:underline dark:text-accent ${focusRing}`}>Show {Math.min(PAGE, rows.length - shown)} more of {rows.length}</button> : null}
      </p>
    </div>
  );
}

function LineDetail({ line, evidence }: { line: BillLine; evidence?: LineEvidence }) {
  const shipment = evidence?.shipment ?? null;
  const facts = [
    line.contract_id ? `Contract ${line.contract_id}` : "No contract",
    shipment ? null : line.shipment_reference ? `Shipment ${line.shipment_reference} is not on record` : "No shipment named",
    evidence?.bols_count ? `${formatNumber(evidence.delivered_weight_kg, " kg")} delivered` : shipment ? "No delivery recorded" : null,
    evidence?.prior_billed_weight ? `${formatNumber(evidence.prior_billed_weight, " kg")} billed earlier` : null,
    evidence?.ambiguity_note,
  ].filter(Boolean);
  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
      <div className="grid content-start gap-1.5 text-xs">
        {line.charges.length ? line.charges.map((charge) => (
          <div key={charge.type} className="flex justify-between gap-3">
            <span className="text-slate-500 dark:text-zinc-400">{CHARGE_LABELS[charge.type] ?? humanize(charge.type)}</span>
            <span className="tabular-nums">{charge.payable === charge.billed ? formatCurrency(charge.billed, true) : <>{formatCurrency(charge.payable, true)} <span className="text-slate-500 dark:text-zinc-400">of {formatCurrency(charge.billed, true)}</span></>}</span>
          </div>
        )) : <p className="text-slate-500 dark:text-zinc-400">Results appear once the audit completes.</p>}
      </div>
      <div className="grid content-start gap-3">
        <ChargeReasons charges={line.charges} />
        <p className="text-xs leading-5 text-slate-500 dark:text-zinc-400">
          {shipment ? <><a className="text-emerald-700 hover:underline dark:text-accent" href={href(`shipments/${encodeURIComponent(shipment.id)}`)}>Shipment {shipment.id}</a> · </> : null}
          {facts.join(" · ")}
        </p>
        {evidence?.prior_bill_ids.length ? (
          <p className="text-xs text-slate-500 dark:text-zinc-400">Earlier invoices: {evidence.prior_bill_ids.map((id, index) => <span key={id}>{index ? ", " : ""}<a className="text-emerald-700 hover:underline dark:text-accent" href={href(`invoices/${encodeURIComponent(id)}`)}>{id}</a></span>)}</p>
        ) : null}
      </div>
    </div>
  );
}
