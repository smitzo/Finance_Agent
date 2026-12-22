import { Check, ChevronDown, LoaderCircle, Play, RotateCcw, ShieldCheck, Sparkles, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { focusRing } from "../../components/ui/Button";
import { auditInvoice, demoInvoices, rupees, summarize, type DemoOutcome, type DemoResult } from "../../demo/demoEngine";

/**
 * The landing page's interactive demo: one click audits a small batch of
 * sample invoices in the browser, then every result can be opened to see its
 * checks. Nothing is sent to the API.
 */

const outcomeCopy: Record<DemoOutcome, { label: string; badge: string; next: string }> = {
  approved: { label: "Approved", badge: "bg-emerald-100 text-emerald-800", next: "Goes straight into the payment file." },
  held: { label: "Held for review", badge: "bg-amber-100 text-amber-900", next: "Waits in the Exceptions queue with this evidence until a reviewer decides." },
  disputed: { label: "Disputed", badge: "bg-orange-100 text-orange-900", next: "Sent back to the carrier; stays in Disputes until a credit note or withdrawal is recorded." },
  rejected: { label: "Rejected", badge: "bg-rose-100 text-rose-800", next: "Never reaches payment; the reason stays on record." },
};

const STEP_MS = 260;

export function WorkflowDemo() {
  const results = useMemo(() => demoInvoices.map(auditInvoice), []);
  const summary = useMemo(() => summarize(results), [results]);
  // How many invoices have been audited so far; -1 before the first run.
  const [audited, setAudited] = useState(-1);
  const [open, setOpen] = useState<string | null>(null);
  const token = useRef(0);
  const running = audited >= 0 && audited < results.length;
  const done = audited === results.length;

  useEffect(() => () => {
    token.current += 1;
  }, []);

  async function run() {
    const mine = token.current + 1;
    token.current = mine;
    setOpen(null);
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    for (let count = reduced ? results.length : 0; count <= results.length; count += 1) {
      if (token.current !== mine) return;
      setAudited(count);
      if (count < results.length) await new Promise((resolve) => window.setTimeout(resolve, STEP_MS));
    }
    // Open the first invoice that needs attention, so the evidence is one glance away.
    setOpen(results.find((item) => item.outcome !== "approved")?.invoice.number ?? null);
  }

  return (
    <div className="overflow-hidden rounded-2xl border border-line bg-white">
      <div className="flex flex-col gap-5 border-b border-slate-200 p-5 md:flex-row md:items-center md:justify-between md:p-7">
        <div className="max-w-xl">
          <p className="text-xs font-bold uppercase tracking-[0.18em] text-emerald-700">Try it</p>
          <h3 className="mt-1 text-xl font-semibold tracking-tight md:text-2xl">Audit a week of carrier invoices</h3>
          <p className="mt-1.5 text-sm leading-6 text-slate-600">
            {results.length} sample invoices from four carriers, checked in your browser against sample contracts and proof of delivery.
          </p>
        </div>
        <button
          onClick={run}
          disabled={running}
          className={`inline-flex h-12 shrink-0 items-center justify-center gap-2 rounded-xl bg-forest-800 px-6 text-sm font-semibold text-white transition hover:bg-forest-700 disabled:opacity-80 ${focusRing}`}
        >
          {running ? <LoaderCircle className="h-4 w-4 animate-spin motion-reduce:animate-none" /> : done ? <RotateCcw className="h-4 w-4" /> : <Play className="h-4 w-4" />}
          {running ? "Auditing…" : done ? "Run again" : `Audit ${results.length} invoices`}
        </button>
      </div>

      <div className="h-1 bg-slate-100" aria-hidden>
        <div className="h-full bg-emerald-500 transition-[width] duration-200 ease-out motion-reduce:transition-none" style={{ width: `${(Math.max(audited, 0) / results.length) * 100}%` }} />
      </div>

      <dl className="grid grid-cols-2 border-b border-slate-200 lg:grid-cols-4" aria-live="polite">
        <Stat label="Billed" value={rupees(summary.billed)} note={`${results.length} invoices`} />
        <Stat label="Approved" value={done ? rupees(summary.approved.value) : "—"} note={done ? `${summary.approved.count} clean invoices` : "after the audit"} tone="good" />
        <Stat label="Held back" value={done ? rupees(summary.heldBack.value) : "—"} note={done ? `${summary.heldBack.count} invoices need attention` : "after the audit"} tone="warn" />
        <Stat label="Overcharges stopped" value={done ? rupees(summary.stopped) : "—"} note={done ? "before payment" : "after the audit"} tone="strong" />
      </dl>

      <div className="hidden grid-cols-[1.4fr_1fr_.8fr_1.5fr_.9fr_24px] gap-6 border-b border-slate-200 bg-slate-50/70 px-6 py-2.5 text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-500 lg:grid">
        <span>Invoice</span><span>Lane</span><span className="pr-4 text-right">Amount</span><span>Finding</span><span>Outcome</span><span />
      </div>
      <ul className="divide-y divide-slate-200">
        {results.map((result, index) => (
          <ResultRow
            key={result.invoice.number}
            result={result}
            state={index < audited ? "done" : running && index === audited ? "checking" : "waiting"}
            open={open === result.invoice.number}
            onToggle={() => setOpen((current) => (current === result.invoice.number ? null : result.invoice.number))}
          />
        ))}
      </ul>

      <p className="flex items-start gap-2 border-t border-slate-200 bg-slate-50/70 px-6 py-4 text-xs leading-5 text-slate-600">
        <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
        Rules check every amount. AI only picks between overlapping contracts and reads messy carrier names. In your workspace the same checks run on your own contracts and shipments.
      </p>
    </div>
  );
}

function Stat({ label, value, note, tone }: { label: string; value: string; note: string; tone?: "good" | "warn" | "strong" }) {
  const color = value === "—" ? "text-slate-300" : tone === "good" ? "text-emerald-700" : tone === "warn" ? "text-amber-700" : tone === "strong" ? "text-forest-800" : "text-slate-950";
  return (
    <div className="border-slate-200 px-5 py-4 even:border-l md:px-6 lg:border-l lg:first:border-l-0">
      <dt className="text-xs font-medium text-slate-500">{label}</dt>
      <dd className={`mt-1 text-xl font-semibold tabular-nums tracking-tight md:text-2xl ${color}`}>{value}</dd>
      <dd className="mt-0.5 text-xs text-slate-500">{note}</dd>
    </div>
  );
}

function ResultRow({ result, state, open, onToggle }: { result: DemoResult; state: "waiting" | "checking" | "done"; open: boolean; onToggle: () => void }) {
  const { invoice } = result;
  const outcome = outcomeCopy[result.outcome];
  const panelId = `demo-${invoice.number.replace(/\W/g, "-")}`;
  const done = state === "done";

  const finding = done ? (
    <span className="min-w-0">
      <span className={`block text-sm font-medium lg:truncate ${result.outcome === "approved" ? "text-slate-700" : "text-slate-950"}`}>
        {result.usedAi ? <><Sparkles className="mr-1 inline h-3.5 w-3.5 -translate-y-px text-emerald-600" aria-hidden /><span className="sr-only">AI assisted: </span></> : null}
        {result.headline}
      </span>
      {result.impact > 0 ? <span className="block text-xs font-semibold tabular-nums text-rose-700">{rupees(result.impact)} {result.outcome === "rejected" ? "blocked" : "overcharged"}</span> : null}
    </span>
  ) : (
    <span className="flex items-center gap-2 text-sm text-slate-400">
      {state === "checking" ? <><LoaderCircle className="h-3.5 w-3.5 animate-spin motion-reduce:animate-none" /> Checking…</> : "Not audited yet"}
    </span>
  );

  const badge = done
    ? <span className={`inline-flex w-fit items-center rounded-full px-2.5 py-1 text-xs font-semibold ${outcome.badge}`}>{outcome.label}</span>
    : <span className="inline-flex w-fit rounded-full bg-slate-100 px-2.5 py-1 text-xs font-semibold text-slate-400">Waiting</span>;

  return (
    <li className={state === "checking" ? "bg-amber-50/50" : open ? "bg-slate-50/60" : undefined}>
      <button
        type="button"
        onClick={onToggle}
        disabled={!done}
        aria-expanded={done ? open : undefined}
        aria-controls={done ? panelId : undefined}
        className={`grid w-full grid-cols-[1fr_auto] items-center gap-x-4 gap-y-2 px-5 py-4 text-left transition enabled:hover:bg-slate-50 md:px-6 lg:grid-cols-[1.4fr_1fr_.8fr_1.5fr_.9fr_24px] lg:gap-x-6 ${focusRing} focus-visible:ring-inset`}
      >
        <span className="min-w-0">
          <span className="block truncate text-sm font-semibold text-slate-950">{invoice.number}</span>
          <span className="block truncate text-xs text-slate-500">{invoice.carrier}<span className="lg:hidden"> · {invoice.lane}</span></span>
        </span>
        <span className="hidden truncate text-sm text-slate-600 lg:block">{invoice.lane}</span>
        <span className="text-right text-sm font-semibold tabular-nums text-slate-950 lg:pr-4">{rupees(invoice.total)}</span>
        <span className="min-w-0 lg:order-none">{finding}</span>
        <span className="flex items-center justify-end gap-3 lg:contents">
          {badge}
          <ChevronDown className={`h-4 w-4 shrink-0 text-slate-400 transition motion-reduce:transition-none ${open ? "rotate-180" : ""} ${done ? "" : "opacity-0"}`} aria-hidden />
        </span>
      </button>
      {done && open ? (
        <div id={panelId} className="px-5 pb-5 md:px-6">
          <div className="grid gap-4 rounded-2xl border border-line bg-white p-4 md:grid-cols-[1fr_.8fr] md:p-5">
            <ul className="grid gap-2.5" aria-label={`Checks for ${invoice.number}`}>
              {result.checks.map((check) => (
                <li key={check.label} className="flex gap-3 text-sm leading-5">
                  <span className={`mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-full ${check.ok ? "bg-emerald-100 text-emerald-700" : "bg-rose-100 text-rose-700"}`}>
                    {check.ok ? <><Check className="h-3 w-3" aria-hidden /><span className="sr-only">Passed:</span></> : <><X className="h-3 w-3" aria-hidden /><span className="sr-only">Failed:</span></>}
                  </span>
                  <span className="min-w-0">
                    <span className="font-semibold text-slate-900">{check.label}</span>
                    <span className="text-slate-600"> · {check.detail}</span>
                    {check.impact ? <span className="block text-xs font-semibold tabular-nums text-rose-700">{rupees(check.impact)} {check.label === "Duplicate" ? "would be paid twice" : "overcharged, incl. fuel surcharge and GST"}</span> : null}
                  </span>
                </li>
              ))}
            </ul>
            <div className="grid content-start gap-3 rounded-xl bg-slate-50 p-4 text-sm">
              <p className="text-xs font-semibold uppercase tracking-[0.12em] text-slate-500">What happens next</p>
              <p className="flex items-center gap-2 font-semibold text-slate-950"><span className={`rounded-full px-2.5 py-1 text-xs ${outcome.badge}`}>{outcome.label}</span></p>
              <p className="leading-6 text-slate-600">{outcome.next}</p>
              {result.impact > 0 ? (
                <p className="border-t border-slate-200 pt-3 text-slate-600">
                  <span className="block text-xs">{result.outcome === "rejected" ? "Kept out of the payment run" : "Overcharge stopped"}</span>
                  <span className="text-lg font-semibold tabular-nums text-slate-950">{rupees(result.impact)}</span>
                </p>
              ) : null}
            </div>
          </div>
        </div>
      ) : null}
    </li>
  );
}
