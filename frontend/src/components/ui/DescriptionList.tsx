import type { ReactNode } from "react";

export function DescriptionList({ items, columns = 2 }: { items: Array<[ReactNode, ReactNode]>; columns?: 1 | 2 | 3 | 4 }) {
  const cols = { 1: "", 2: "sm:grid-cols-2", 3: "sm:grid-cols-2 lg:grid-cols-3", 4: "sm:grid-cols-2 lg:grid-cols-4" }[columns];
  return (
    <dl className={`grid gap-x-6 gap-y-4 ${cols}`}>
      {items.map(([label, value], index) => (
        <div key={index} className="min-w-0">
          <dt className="text-[11px] font-semibold uppercase tracking-[0.08em] text-slate-400 dark:text-zinc-500">{label}</dt>
          <dd className="mt-1 break-words text-sm font-medium text-slate-900 dark:text-white">{value ?? "—"}</dd>
        </div>
      ))}
    </dl>
  );
}
