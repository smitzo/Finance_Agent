import { useState, type ReactNode } from "react";

/**
 * Small single-series charts for Analytics. One hue (emerald) encodes magnitude,
 * so no legend is needed; every mark has a hover/focus tooltip and each chart
 * has a table view next to it on the page.
 */

export type ColumnDatum = { key: string; label: string; value: number; tooltip: ReactNode };

export function ColumnChart({ data, formatValue, ariaLabel }: { data: ColumnDatum[]; formatValue: (value: number) => string; ariaLabel: string }) {
  const [active, setActive] = useState<string | null>(null);
  const max = Math.max(...data.map((item) => item.value), 0);
  const ticks = max ? [max, max / 2, 0] : [0];
  const activeItem = data.find((item) => item.key === active) ?? null;
  return (
    <div className="relative" role="figure" aria-label={ariaLabel}>
      <div className="grid grid-cols-[auto_1fr] gap-3">
        <div className="flex h-56 flex-col justify-between pb-6 text-right text-[11px] tabular-nums text-slate-400 dark:text-zinc-500" aria-hidden>
          {ticks.map((tick) => <span key={tick} className="-translate-y-1/2 first:translate-y-0 last:translate-y-0">{formatValue(tick)}</span>)}
        </div>
        <div className="relative h-56">
          <div className="pointer-events-none absolute inset-x-0 top-0 bottom-6 flex flex-col justify-between" aria-hidden>
            {ticks.map((tick) => <span key={tick} className="border-t border-dashed border-slate-200 dark:border-white/10" />)}
          </div>
          <div className="absolute inset-x-0 top-0 bottom-6 flex items-end gap-[2px]">
            {data.map((item) => {
              const height = max ? Math.max(2, (item.value / max) * 100) : 0;
              const on = active === item.key;
              return (
                <button
                  key={item.key}
                  type="button"
                  aria-label={`${item.label}: ${formatValue(item.value)}`}
                  onMouseEnter={() => setActive(item.key)}
                  onMouseLeave={() => setActive(null)}
                  onFocus={() => setActive(item.key)}
                  onBlur={() => setActive(null)}
                  className="group relative flex h-full flex-1 items-end justify-center focus-visible:outline-none"
                >
                  <span
                    className={`block w-full max-w-[44px] rounded-t-[4px] transition-colors ${on ? "bg-emerald-700 dark:bg-emerald-300" : "bg-emerald-500 dark:bg-emerald-400/80"} group-focus-visible:ring-2 group-focus-visible:ring-emerald-500 group-focus-visible:ring-offset-2 dark:group-focus-visible:ring-offset-forest-900`}
                    style={{ height: `${height}%` }}
                  />
                </button>
              );
            })}
          </div>
          <div className="absolute inset-x-0 bottom-0 flex gap-[2px] text-[11px] text-slate-500 dark:text-zinc-400" aria-hidden>
            {data.map((item, index) => (
              <span key={item.key} className="flex-1 truncate text-center">
                {data.length > 12 && index % 2 ? "" : item.label}
              </span>
            ))}
          </div>
          {activeItem ? (
            <div
              role="tooltip"
              className="pointer-events-none absolute top-2 z-10 min-w-[180px] -translate-x-1/2 rounded-xl border border-slate-200 bg-white p-3 text-xs shadow-lg dark:border-white/10 dark:bg-forest-900"
              style={{ left: `${Math.min(85, Math.max(15, ((data.indexOf(activeItem) + 0.5) / data.length) * 100))}%` }}
            >
              {activeItem.tooltip}
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}

export type BarDatum = { key: string; label: ReactNode; value: number; display: string; detail?: ReactNode; href?: string };

/** Horizontal bars ranked by value, labelled directly (no legend, no axis needed). */
export function BarList({ data, empty }: { data: BarDatum[]; empty: ReactNode }) {
  if (!data.length) return <>{empty}</>;
  const max = Math.max(...data.map((item) => item.value), 0);
  return (
    <ul className="grid gap-3">
      {data.map((item) => {
        const body = (
          <>
            <div className="flex items-baseline justify-between gap-3 text-sm">
              <span className="min-w-0 truncate font-medium">{item.label}</span>
              <span className="shrink-0 tabular-nums text-slate-600 dark:text-zinc-300">{item.display}</span>
            </div>
            <div className="mt-1.5 h-2 rounded-full bg-slate-100 dark:bg-white/[0.07]">
              <div className="h-full rounded-full bg-emerald-500 dark:bg-emerald-400/80" style={{ width: `${max ? Math.max(1.5, (item.value / max) * 100) : 0}%` }} />
            </div>
            {item.detail ? <p className="mt-1 text-xs text-slate-500 dark:text-zinc-400">{item.detail}</p> : null}
          </>
        );
        return (
          <li key={item.key}>
            {item.href ? (
              <a href={item.href} className="block rounded-lg p-1 -m-1 hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 dark:hover:bg-white/[0.04]">{body}</a>
            ) : body}
          </li>
        );
      })}
    </ul>
  );
}
