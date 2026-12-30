import { AlertTriangle, CheckCircle2, XCircle } from "lucide-react";
import { useState } from "react";
import { humanize } from "../../lib/format";
import type { Issue } from "../../types";

const severityRank: Record<string, number> = { error: 0, warn: 1, ok: 2 };

function SeverityIcon({ severity }: { severity: string }) {
  if (severity === "error") return <span className="grid h-7 w-7 shrink-0 place-items-center rounded-lg bg-rose-50 text-rose-600 dark:bg-rose-400/10 dark:text-rose-300"><XCircle className="h-4 w-4" /></span>;
  if (severity === "warn") return <span className="grid h-7 w-7 shrink-0 place-items-center rounded-lg bg-amber-50 text-amber-600 dark:bg-amber-400/10 dark:text-amber-300"><AlertTriangle className="h-4 w-4" /></span>;
  return <span className="grid h-7 w-7 shrink-0 place-items-center rounded-lg bg-emerald-50 text-emerald-600 dark:bg-emerald-400/10 dark:text-emerald-300"><CheckCircle2 className="h-4 w-4" /></span>;
}

/** Audit findings, problems first; passed checks collapse behind a toggle. */
export function FindingsList({ findings, emptyText = "No findings recorded yet." }: { findings: Issue[]; emptyText?: string }) {
  const [showPassed, setShowPassed] = useState(false);
  const [limit, setLimit] = useState(50);
  const sorted = [...findings].sort((a, b) => (severityRank[a.severity] ?? 3) - (severityRank[b.severity] ?? 3));
  const problems = sorted.filter((item) => item.severity !== "ok");
  const passed = sorted.filter((item) => item.severity === "ok");
  if (!findings.length) return <p className="rounded-xl border border-dashed border-slate-200 p-4 text-sm text-slate-500 dark:border-white/10 dark:text-zinc-400">{emptyText}</p>;
  const visible = showPassed ? sorted : problems;
  return (
    <div className="grid gap-2">
      {visible.slice(0, limit).map((finding, index) => (
        <div key={`${finding.code}-${index}`} className="flex items-start gap-3 rounded-xl border border-slate-200 p-3 dark:border-white/10">
          <SeverityIcon severity={finding.severity} />
          <div className="min-w-0">
            <p className="text-sm font-semibold">{finding.line ? `Line ${finding.line}: ` : ""}{humanize(finding.code)}</p>
            <p className="mt-0.5 break-words text-xs leading-5 text-slate-500 dark:text-zinc-400">{finding.message}</p>
          </div>
        </div>
      ))}
      {visible.length > limit ? <button onClick={() => setLimit((value) => value + 50)} className="justify-self-start rounded text-xs font-semibold text-emerald-700 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 dark:text-accent">Show {Math.min(50, visible.length - limit)} more of {visible.length}</button> : null}
      {!problems.length && !showPassed ? <p className="rounded-xl bg-emerald-50 p-3 text-sm text-emerald-800 dark:bg-emerald-400/10 dark:text-emerald-100">All {passed.length} checks passed.</p> : null}
      {passed.length ? (
        <button onClick={() => setShowPassed((value) => !value)} className="justify-self-start rounded text-xs font-semibold text-emerald-700 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 dark:text-accent">
          {showPassed ? "Hide passed checks" : `Show ${passed.length} passed checks`}
        </button>
      ) : null}
    </div>
  );
}

/** One-line summary of a bill's top issue, for tables. */
export function IssueSummary({ issues, count = issues.length }: { issues: Issue[]; count?: number }) {
  const top = [...issues].sort((a, b) => (severityRank[a.severity] ?? 3) - (severityRank[b.severity] ?? 3))[0];
  if (!top) return <span className="text-xs text-slate-400">—</span>;
  return (
    <span className="flex min-w-0 items-center gap-1.5 text-xs">
      <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${top.severity === "error" ? "bg-rose-500" : top.severity === "warn" ? "bg-amber-500" : "bg-emerald-500"}`} />
      <span className="truncate text-slate-600 dark:text-zinc-300" title={top.message}>{humanize(top.code)}</span>
      {count > 1 ? <span className="shrink-0 text-slate-400">+{count - 1}</span> : null}
    </span>
  );
}
