import { AlertTriangle, CheckCircle2, CircleDashed, Clock3, LoaderCircle, OctagonX, ShieldAlert, XCircle } from "lucide-react";
import type { BillStatus } from "../../types";
import { Badge, type BadgeTone } from "./Badge";

const config: Record<BillStatus, { label: string; tone: BadgeTone; icon: typeof Clock3 }> = {
  pending: { label: "Queued", tone: "neutral", icon: CircleDashed },
  processing: { label: "Auditing", tone: "info", icon: LoaderCircle },
  awaiting_review: { label: "Needs review", tone: "warn", icon: Clock3 },
  approved: { label: "Approved", tone: "good", icon: CheckCircle2 },
  disputed: { label: "Disputed", tone: "danger", icon: ShieldAlert },
  rejected: { label: "Rejected", tone: "danger", icon: XCircle },
  failed: { label: "Audit failed", tone: "danger", icon: OctagonX },
};

export const billStatuses = Object.keys(config) as BillStatus[];

export function statusLabel(status: string) {
  return config[status as BillStatus]?.label ?? status.replaceAll("_", " ");
}

export function StatusBadge({ status }: { status: string }) {
  const entry = config[status as BillStatus];
  if (!entry) return <Badge>{status.replaceAll("_", " ")}</Badge>;
  const Icon = entry.icon;
  return (
    <Badge tone={entry.tone}>
      <Icon className={`h-3 w-3 ${status === "processing" ? "animate-spin motion-reduce:animate-none" : ""}`} />
      {entry.label}
    </Badge>
  );
}

export function SeverityBadge({ severity }: { severity: string }) {
  if (severity === "error") return <Badge tone="danger"><XCircle className="h-3 w-3" />Error</Badge>;
  if (severity === "warn") return <Badge tone="warn"><AlertTriangle className="h-3 w-3" />Warning</Badge>;
  return <Badge tone="good"><CheckCircle2 className="h-3 w-3" />Passed</Badge>;
}
