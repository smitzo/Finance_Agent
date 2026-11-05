import type { ReactNode } from "react";

type Tab = { id: string; label: string; count?: number; icon?: ReactNode };

export function Tabs({ tabs, active, onChange }: { tabs: Tab[]; active: string; onChange: (id: string) => void }) {
  return (
    <div role="tablist" className="flex gap-1 overflow-x-auto border-b border-slate-200 dark:border-white/10">
      {tabs.map((tab) => {
        const selected = tab.id === active;
        return (
          <button
            key={tab.id}
            role="tab"
            aria-selected={selected}
            onClick={() => onChange(tab.id)}
            className={`-mb-px flex items-center gap-2 whitespace-nowrap border-b-2 px-3 py-2.5 text-sm font-medium transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-emerald-500 ${
              selected
                ? "border-[#173b33] text-slate-950 dark:border-[#d8ff5f] dark:text-white"
                : "border-transparent text-slate-500 hover:text-slate-900 dark:text-zinc-400 dark:hover:text-white"
            }`}
          >
            {tab.icon}
            {tab.label}
            {tab.count != null ? <span className="rounded-full bg-slate-100 px-1.5 text-[11px] text-slate-600 dark:bg-white/10 dark:text-zinc-300">{tab.count}</span> : null}
          </button>
        );
      })}
    </div>
  );
}

/** Pill-style segmented filter used in toolbars. */
export function Segmented<T extends string>({ options, value, onChange }: { options: Array<{ id: T; label: string; count?: number }>; value: T; onChange: (id: T) => void }) {
  return (
    <div className="flex gap-1 overflow-x-auto rounded-xl bg-slate-100 p-1 dark:bg-white/[0.06]">
      {options.map((option) => (
        <button
          key={option.id}
          onClick={() => onChange(option.id)}
          aria-pressed={value === option.id}
          className={`whitespace-nowrap rounded-lg px-3 py-1.5 text-xs font-medium transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 ${
            value === option.id ? "bg-white text-slate-950 shadow-sm dark:bg-white/15 dark:text-white" : "text-slate-500 hover:text-slate-900 dark:text-zinc-400 dark:hover:text-white"
          }`}
        >
          {option.label}
          {option.count != null ? <span className="ml-1.5 text-slate-400">{option.count}</span> : null}
        </button>
      ))}
    </div>
  );
}
