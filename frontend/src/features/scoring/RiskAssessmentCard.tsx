import { Card, CardBody, CardHeader } from "../../components/ui/Card";
import { formatCurrency } from "../../lib/format";
import type { BillEvidence } from "../../types";

export function RiskAssessmentCard({ evidence }: { evidence: BillEvidence }) {
  const risk = evidence.risk_assessment;
  return <Card>
    <CardHeader title={risk ? `Review risk · ${risk.score}/100` : "Review risk · Not scored"}
      description="A review priority score, not a fraud probability. Payment holds apply independently." />
    <CardBody className="grid gap-3 text-sm">
      {risk ? <>
        <p>Identified overcharge: <strong>{risk.identified_overcharge == null ? "Not quantified" : formatCurrency(risk.identified_overcharge, true)}</strong></p>
        <p className="text-xs text-slate-500 dark:text-zinc-400">Quantified findings only; further exposure may be unresolved.</p>
        {risk.contributions.map((item) => <div key={item.factor} className="flex justify-between gap-3"><span>{item.factor}</span><span className="tabular-nums">+{item.points}</span></div>)}
        <p className="text-xs text-slate-500 dark:text-zinc-400">Policy v{evidence.scoring_policy?.version ?? 0} · Total capped at 100</p>
      </> : <p className="text-slate-500 dark:text-zinc-400">Available after an audit using the scoring engine. Earlier invoices can be re-audited.</p>}
    </CardBody>
  </Card>;
}
