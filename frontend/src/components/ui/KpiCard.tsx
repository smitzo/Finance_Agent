import type { ReactNode } from "react";

type KpiCardProps = {
  label: string;
  value: ReactNode;
  detail?: ReactNode;
  icon?: ReactNode;
  tone?: "default" | "good" | "warn" | "danger" | "dark";
  href?: string;
};

const toneClass = {
  default: "border-slate-200/90 bg-white dark:border-white/10 dark:bg-white/[0.04]",
  good: "border-emerald-200 bg-emerald-50/60 dark:border-emerald-400/20 dark:bg-emerald-400/[0.06]",
  warn: "border-amber-200 bg-amber-50/60 dark:border-amber-400/20 dark:bg-amber-400/[0.06]",
  danger: "border-rose-200 bg-rose-50/60 dark:border-rose-400/20 dark:bg-rose-400/[0.06]",
  dark: "border-transparent bg-[#102e27] text-white",
};

export function KpiCard({ label, value, detail, icon, tone = "default", href }: KpiCardProps) {
  const body = (
    <>
      <div className="flex items-start justify-between gap-3">
        <p className={`text-xs font-medium ${tone === "dark" ? "text-white/55" : "text-slate-500 dark:text-zinc-400"}`}>{label}</p>
        {icon ? <span className={`grid h-8 w-8 place-items-center rounded-lg ${tone === "dark" ? "bg-[#d8ff5f] text-[#07110f]" : "bg-slate-100 text-slate-600 dark:bg-white/10 dark:text-zinc-200"}`}>{icon}</span> : null}
      </div>
      <p className="mt-3 text-2xl font-semibold tracking-[-0.02em] tabular-nums">{value}</p>
      {detail ? <p className={`mt-1 text-xs ${tone === "dark" ? "text-white/50" : "text-slate-500 dark:text-zinc-400"}`}>{detail}</p> : null}
    </>
  );
  const className = `block rounded-2xl border p-4 shadow-sm shadow-slate-200/30 dark:shadow-none ${toneClass[tone]}`;
  if (href) {
    return <a href={href} className={`${className} transition hover:-translate-y-0.5 hover:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 motion-reduce:transform-none`}>{body}</a>;
  }
  return <div className={className}>{body}</div>;
}
