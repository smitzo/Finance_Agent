import { Check, CheckCircle2, CircleAlert, FileText, LoaderCircle, Play, RotateCcw, ShieldCheck, XCircle } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { focusRing } from "../../components/ui/Button";
import {
  demoBatchBills,
  demoScenarios,
  processDemoBill,
  type DemoBillInput,
  type DemoRun,
  type DemoScenario,
  type DemoStage,
} from "../../demo/demoEngine";

/**
 * The landing page's interactive demo: pick a sample invoice, run the audit and
 * watch the same steps the product takes. Runs entirely in the browser on
 * sample data; nothing is sent to the API.
 */

const stageCopy: Record<DemoStage["id"], { title: string; skipped?: string }> = {
  intake: { title: "Invoice received" },
  queue: { title: "Queued for audit" },
  graph: { title: "Evidence matched" },
  rules: { title: "Financial checks" },
  model: { title: "AI assist", skipped: "Not needed" },
  decision: { title: "Decision" },
  persist: { title: "Recorded in audit trail" },
};

const decisionCopy: Record<DemoRun["decision"], { label: string; tone: string; icon: typeof CheckCircle2; next: string }> = {
  auto_approve: { label: "Approved automatically", tone: "border-emerald-300 bg-emerald-50 text-emerald-950", icon: CheckCircle2, next: "Goes straight to the payment file." },
  flag: { label: "Held for review", tone: "border-amber-300 bg-amber-50 text-amber-950", icon: CircleAlert, next: "Waits in the Exceptions queue with the evidence a reviewer needs." },
  dispute: { label: "Disputed with the carrier", tone: "border-orange-300 bg-orange-50 text-orange-950", icon: CircleAlert, next: "Moves to Disputes until a credit note or withdrawal is recorded." },
  reject: { label: "Rejected", tone: "border-rose-300 bg-rose-50 text-rose-950", icon: XCircle, next: "Never reaches payment; the reason stays on record." },
};

function sampleFor(scenario: DemoScenario): DemoBillInput {
  return demoBatchBills.find((bill) => bill.demo_scenario === scenario.id) ?? demoBatchBills[0];
}

const rupees = (value: number) => `₹${value.toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;

export function WorkflowDemo() {
  const [scenarioId, setScenarioId] = useState(demoScenarios[0].id);
  const [visible, setVisible] = useState(0);
  const [running, setRunning] = useState(false);
  const token = useRef(0);
  const scenario = demoScenarios.find((item) => item.id === scenarioId) ?? demoScenarios[0];
  const bill = sampleFor(scenario);
  const run = useMemo(() => processDemoBill(bill, scenario), [bill, scenario]);
  const total = run.stages.length;
  const done = visible >= total;

  useEffect(() => () => {
    token.current += 1;
  }, []);

  function choose(id: DemoScenario["id"]) {
    token.current += 1;
    setScenarioId(id);
    setVisible(0);
    setRunning(false);
  }

  async function start() {
    const mine = token.current + 1;
    token.current = mine;
    setVisible(0);
    setRunning(true);
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    for (let step = 1; step <= total; step += 1) {
      await new Promise((resolve) => window.setTimeout(resolve, reduced ? 0 : step === 1 ? 200 : 420));
      if (token.current !== mine) return;
      setVisible(step);
    }
    setRunning(false);
  }

  const decision = decisionCopy[run.decision];
  const DecisionIcon = decision.icon;
  const problems = run.findings.filter((item) => item.severity !== "ok");
  const passes = run.findings.filter((item) => item.severity === "ok");

  return (
    <div className="overflow-hidden rounded-[28px] border border-slate-200 bg-white shadow-[0_30px_80px_rgba(7,17,15,.08)]">
      <div className="flex flex-col gap-4 border-b border-slate-200 bg-slate-50/70 p-5 md:flex-row md:items-center md:justify-between md:p-6">
        <div>
          <p className="text-xs font-bold uppercase tracking-[0.18em] text-emerald-700">Try it</p>
          <h3 className="mt-1 text-xl font-semibold tracking-tight">Pick a sample invoice and run the audit</h3>
        </div>
        <p className="max-w-sm text-xs leading-5 text-slate-500">Sample data, processed in your browser. In your workspace the same checks run on your own contracts and shipments.</p>
      </div>

      <div className="grid lg:grid-cols-[300px_1fr]">
        <div role="radiogroup" aria-label="Sample invoices" className="grid content-start gap-2 border-b border-slate-200 p-4 lg:border-b-0 lg:border-r">
          {demoScenarios.map((item) => {
            const selected = item.id === scenarioId;
            return (
              <button
                key={item.id}
                role="radio"
                aria-checked={selected}
                onClick={() => choose(item.id)}
                className={`rounded-2xl border p-3.5 text-left transition ${focusRing} ${selected ? "border-forest-800 bg-forest-800 text-white" : "border-slate-200 bg-white hover:border-emerald-300 hover:bg-emerald-50/40"}`}
              >
                <span className={`text-[10px] font-bold uppercase tracking-[0.14em] ${selected ? "text-accent" : "text-emerald-700"}`}>{item.eyebrow}</span>
                <span className="mt-1 block text-sm font-semibold">{item.name}</span>
                <span className={`mt-1 block text-xs leading-5 ${selected ? "text-white/65" : "text-slate-500"}`}>{item.description}</span>
              </button>
            );
          })}
        </div>

        <div className="grid min-w-0 content-start gap-5 p-5 md:p-6">
          <div className="flex flex-col gap-4 rounded-2xl border border-slate-200 p-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex min-w-0 items-center gap-3">
              <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-emerald-50 text-emerald-700"><FileText className="h-5 w-5" /></span>
              <div className="min-w-0">
                <p className="truncate font-semibold">{bill.bill_number}</p>
                <p className="truncate text-xs text-slate-500">{bill.carrier_name} · {bill.lane} · {bill.billed_weight_kg.toLocaleString("en-IN")} kg</p>
              </div>
            </div>
            <div className="flex items-center gap-3">
              <span className="text-lg font-semibold tabular-nums">{rupees(bill.total_amount)}</span>
              <button
                onClick={start}
                disabled={running}
                className={`inline-flex h-10 items-center gap-2 rounded-xl bg-forest-800 px-4 text-sm font-semibold text-white transition hover:bg-forest-700 disabled:opacity-70 ${focusRing}`}
              >
                {running ? <LoaderCircle className="h-4 w-4 animate-spin" /> : done ? <RotateCcw className="h-4 w-4" /> : <Play className="h-4 w-4" />}
                {running ? "Auditing" : done ? "Run again" : "Run audit"}
              </button>
            </div>
          </div>

          <ol className="grid gap-2 sm:grid-cols-4 xl:grid-cols-7" aria-label="Audit steps">
            {run.stages.map((stage, index) => {
              const complete = visible > index;
              const active = running && visible === index;
              const copy = stageCopy[stage.id];
              return (
                <li
                  key={stage.id}
                  className={`rounded-xl border p-3 transition ${complete ? (stage.skipped ? "border-slate-200 bg-slate-50" : "border-emerald-200 bg-emerald-50/70") : active ? "border-amber-300 bg-amber-50" : "border-slate-200 opacity-60"}`}
                >
                  <span className={`grid h-6 w-6 place-items-center rounded-full text-[11px] font-bold ${complete && !stage.skipped ? "bg-emerald-600 text-white" : "bg-slate-200 text-slate-600"}`}>
                    {complete && !stage.skipped ? <Check className="h-3.5 w-3.5" /> : index + 1}
                  </span>
                  <p className="mt-2 text-xs font-semibold leading-4">{copy.title}</p>
                  <p className="mt-0.5 text-[11px] leading-4 text-slate-500">{complete && stage.skipped ? copy.skipped ?? "Skipped" : complete ? "Done" : "Waiting"}</p>
                </li>
              );
            })}
          </ol>

          <div className="grid gap-5 xl:grid-cols-2" aria-live="polite">
            <section className={`rounded-2xl border border-slate-200 p-4 transition-opacity ${visible >= 4 ? "opacity-100" : "opacity-40"}`}>
              <h4 className="text-sm font-semibold">What the audit found</h4>
              {visible >= 4 ? (
                <ul className="mt-3 grid gap-2">
                  {[...problems, ...passes].slice(0, 6).map((item) => (
                    <li key={item.code} className="flex gap-2.5 text-xs leading-5">
                      {item.severity === "error" ? <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" /> : item.severity === "warn" ? <CircleAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" /> : <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />}
                      <span className="text-slate-700">{item.message}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-3 text-xs text-slate-500">Run the audit to see each check against the contract, shipment and proof of delivery.</p>
              )}
            </section>

            <section className={`rounded-2xl border p-4 transition-all ${visible >= 6 ? decision.tone : "border-slate-200 opacity-40"}`}>
              <h4 className="text-sm font-semibold">Outcome</h4>
              {visible >= 6 ? (
                <>
                  <p className="mt-3 flex items-center gap-2 text-lg font-semibold"><DecisionIcon className="h-5 w-5" /> {decision.label}</p>
                  <p className="mt-2 text-xs leading-5 opacity-80">{run.explanation}</p>
                  <div className="mt-4 flex items-center justify-between border-t border-current/10 pt-3 text-xs">
                    <span>{decision.next}</span>
                    <span className="shrink-0 pl-3 font-semibold tabular-nums">{Math.round(run.confidence * 100)}% confidence</span>
                  </div>
                </>
              ) : (
                <p className="mt-3 text-xs text-slate-500">Clean invoices are approved; anything else is held, disputed or rejected with its reason.</p>
              )}
            </section>
          </div>

          <p className="flex items-center gap-2 text-[11px] text-slate-500">
            <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" /> Money checks are deterministic. AI only helps match carrier names and choose between overlapping contracts.
          </p>
        </div>
      </div>
    </div>
  );
}
