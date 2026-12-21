import { useEffect, useState } from "react";
import { Button } from "../../components/ui/Button";
import { Card, CardBody, CardHeader } from "../../components/ui/Card";
import { Input } from "../../components/ui/Input";
import { ErrorState, LoadingBlock } from "../../components/ui/States";
import { useAuth } from "../../context/AuthContext";
import { api } from "../../lib/api";
import { formatDateTime } from "../../lib/format";
import { useAsync } from "../../lib/useAsync";
import type { PolicyPreview, ScoringPolicy } from "../../types";

const fields = [
  ["error_penalty", "Error deduction", 1], ["warning_penalty", "Warning deduction", 1],
  ["ambiguity_penalty", "Ambiguity deduction", 1], ["auto_approve_threshold", "Auto-approval threshold", 1],
  ["dispute_threshold", "Dispute threshold", 1], ["error_points", "Error risk points", 100],
  ["warning_points", "Warning risk points", 100], ["ambiguity_points", "Ambiguity risk points", 100],
] as const;

export function ScoringPolicyTab() {
  const { can, canChange } = useAuth();
  // Admins can try a configuration and preview its routing effect; activating
  // it is refused in the shared demo, where it would change every visitor's view.
  const editable = can("settings:manage");
  const canActivate = canChange("settings:manage");
  const state = useAsync(async () => ({ ...(await api.scoringPolicy()), history: await api.scoringHistory() }), []);
  const [config, setConfig] = useState<ScoringPolicy | null>(null);
  const [preview, setPreview] = useState<PolicyPreview | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  useEffect(() => { if (state.data) { setConfig(state.data.active.config); setPreview(null); } }, [state.data]);

  function change(next: ScoringPolicy) { setConfig(next); setPreview(null); setNotice(""); setError(""); }
  async function run(activate: boolean) {
    if (!config || !state.data) return;
    setBusy(true); setError(""); setNotice("");
    try {
      if (activate) {
        const saved = await api.saveScoring(config, state.data.active.version, reason);
        setNotice(`Policy v${saved.version} activated for new audits. Existing audits retain their policy.`);
        setReason(""); setPreview(null); await state.reload();
      } else setPreview(await api.previewScoring(config));
    } catch (err) { setError(err instanceof Error ? err.message : "Could not update policy."); }
    finally { setBusy(false); }
  }
  if (state.error) return <Card><ErrorState message={state.error} onRetry={state.reload} /></Card>;
  if (!config || !state.data) return <Card><LoadingBlock rows={6} /></Card>;

  return <div className="grid gap-5">
    <Card><CardHeader title={`Scoring policy · v${state.data.active.version}`}
      description="Routing controls payment decisions. Risk points prioritize review on a 0–100 scale. Defaults are heuristics, not calibrated probabilities."
      actions={editable ? <Button variant="secondary" disabled={busy} onClick={() => change(state.data!.defaults)}>Use defaults</Button> : undefined} />
      <CardBody className="grid gap-5">
        <p className="text-sm text-slate-500 dark:text-zinc-400">Duplicates remain rejected. Carrier and weight errors remain disputed. Any error prevents automatic approval, even with a zero deduction.</p>
        <fieldset disabled={!editable || busy} className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {fields.map(([key, label, max]) => <Input key={key} label={label} type="number" min={0} max={max} step={max === 1 ? 0.01 : 1}
            value={Number.isFinite(config[key]) ? config[key] : ""} onChange={(event) => change({ ...config, [key]: event.target.value === "" ? NaN : Number(event.target.value) })} />)}
        </fieldset>
        <div className="grid gap-5 md:grid-cols-2">
          {(["amount_bands", "percentage_bands"] as const).map((key) => <fieldset key={key} disabled={!editable || busy} className="grid gap-3">
            <legend className="mb-3 font-semibold">{key === "amount_bands" ? "Identified overcharge · INR" : "Overcharge as % of invoice total"}</legend>
            <p className="text-xs text-slate-500 dark:text-zinc-400">Use points from the highest matching minimum. First band must be 0 → 0.</p>
            {config[key].map((band, index) => <div key={index} className="grid grid-cols-[1fr_1fr_auto] items-end gap-2">
              <Input label={`Minimum ${index + 1}`} type="number" min={0} value={Number.isFinite(band.minimum) ? band.minimum : ""}
                onChange={(event) => change({ ...config, [key]: config[key].map((b, i) => i === index ? { ...b, minimum: event.target.value === "" ? NaN : Number(event.target.value) } : b) })} />
              <Input label={`Points ${index + 1}`} type="number" min={0} max={100} step={1} value={Number.isFinite(band.points) ? band.points : ""}
                onChange={(event) => change({ ...config, [key]: config[key].map((b, i) => i === index ? { ...b, points: event.target.value === "" ? NaN : Number(event.target.value) } : b) })} />
              {editable ? <Button variant="ghost" aria-label={`Remove ${key} band ${index + 1}`} disabled={index === 0 || busy} onClick={() => change({ ...config, [key]: config[key].filter((_, i) => i !== index) })}>×</Button> : null}
            </div>)}
            {editable ? <Button variant="secondary" disabled={busy || config[key].length >= 20} onClick={() => { const last = config[key].at(-1)!; change({ ...config, [key]: [...config[key], { minimum: last.minimum + 1, points: last.points }] }); }}>Add band</Button> : null}
          </fieldset>)}
        </div>
        {editable ? <>
          {canActivate ? <Input label="Reason for policy change" value={reason} minLength={3} maxLength={2000} disabled={busy} onChange={(event) => setReason(event.target.value)} /> : null}
          <div className="flex flex-wrap gap-3"><Button variant="secondary" disabled={busy} onClick={() => void run(false)}>Preview routing changes</Button>
            {canActivate ? <Button disabled={busy || !preview || reason.trim().length < 3} loading={busy} onClick={() => void run(true)}>Activate policy</Button> : null}</div>
          {canActivate ? null : <p className="text-sm text-slate-500">Preview works here; activating a policy is not available in the shared demo workspace.</p>}
        </> : <p className="text-sm text-slate-500">Only workspace admins can change scoring policies.</p>}
        {error ? <p role="alert" className="text-sm text-rose-600 dark:text-rose-300">{error}</p> : null}
        {notice ? <p role="status" className="text-sm text-emerald-700 dark:text-emerald-300">{notice}</p> : null}
      </CardBody>
    </Card>
    {preview ? <Card><CardHeader title="Routing preview" description={preview.note} /><CardBody className="grid gap-3 text-sm">
      <p>{preview.evaluated} evaluated · {preview.skipped} skipped · {preview.routing_changed} routing changes · {preview.risk_changed} risk changes</p>
      {!preview.evaluated ? <p>No eligible audit history yet. Activating this policy has no historical validation.</p> : null}
      <ul className="max-h-72 space-y-2 overflow-y-auto">{preview.items.filter((r) => r.before !== r.after || r.before_risk !== r.after_risk).map((r) => <li key={r.bill_id}>{r.bill_number}: {r.before} → {r.after} · Risk {r.before_risk ?? "unscored"} → {r.after_risk}</li>)}</ul>
    </CardBody></Card> : null}
    <Card><CardHeader title="Policy history" description="Each activation retains the configuration, author and reason. Historical audit scores are unchanged." />
      <CardBody><ul className="grid gap-4 text-sm">{state.data.history.length ? state.data.history.map((item) => <li key={item.version}>
        <p className="font-semibold">v{item.version} · {item.created_by} · {formatDateTime(item.created_at)}</p><p>{item.reason}</p>
        <details className="mt-2"><summary className="cursor-pointer text-slate-500">View configuration</summary><pre className="mt-2 overflow-x-auto text-xs">{JSON.stringify(item.config, null, 2)}</pre></details>
      </li>) : <li>Application defaults are active. No custom policy has been activated.</li>}</ul></CardBody>
    </Card>
  </div>;
}
