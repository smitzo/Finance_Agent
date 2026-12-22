import type { ReactNode } from "react";

type KpiCardProps = {
  label: string;
  value: ReactNode;
  detail?: ReactNode;
  icon?: ReactNode;
  tone?: "default" | "good" | "warn" | "danger";
  href?: string;
};

const toneClass = {
  default: "border-line bg-white dark:border-white/10 dark:bg-white/[0.04]",
  good: "border-emerald-200 bg-emerald-50/60 dark:border-emerald-400/20 dark:bg-emerald-400/[0.06]",
  warn: "border-amber-200 bg-amber-50/60 dark:border-amber-400/20 dark:bg-amber-400/[0.06]",
  danger: "border-rose-200 bg-rose-50/60 dark:border-rose-400/20 dark:bg-rose-400/[0.06]",
};

export function KpiCard({ label, value, detail, icon, tone = "default", href }: KpiCardProps) {
  const body = (
    <>
      <div className="flex items-start justify-between gap-3">
        <p className={`text-xs font-medium text-slate-500 dark:text-zinc-400`}>{label}</p>
        {icon ? <span className={`grid h-8 w-8 place-items-center rounded-lg bg-slate-100 text-slate-600 dark:bg-white/10 dark:text-zinc-200`}>{icon}</span> : null}
      </div>
      <p className="mt-3 text-2xl font-semibold tracking-[-0.02em] tabular-nums">{value}</p>
      {detail ? <p className={`mt-1 text-xs text-slate-500 dark:text-zinc-400`}>{detail}</p> : null}
    </>
  );
  const className = `block rounded-2xl border p-4 shadow-card dark:shadow-none ${toneClass[tone]}`;
  if (href) {
    return <a href={href} className={`${className} transition hover:-translate-y-0.5 hover:border-emerald-300 hover:shadow-card-hover active:translate-y-0 active:bg-emerald-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 motion-reduce:transform-none dark:hover:border-emerald-400/30 dark:active:bg-emerald-400/[0.08]`}>{body}</a>;
  }
  return <div className={className}>{body}</div>;
}
