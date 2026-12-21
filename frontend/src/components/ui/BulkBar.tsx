import { X } from "lucide-react";
import type { ReactNode } from "react";

/** Shown above a table while rows are selected: the count, a way out, and the actions allowed. */
export function BulkBar({ count, onClear, children }: { count: number; onClear: () => void; children: ReactNode }) {
  if (!count) return null;
  return (
    <div
      role="region"
      aria-label="Bulk actions"
      className="sticky top-16 z-20 flex flex-wrap items-center gap-2 border-b border-emerald-200 bg-emerald-50/95 px-4 py-2.5 backdrop-blur dark:border-accent/20 dark:bg-forest-850/95"
    >
      <span className="text-sm font-semibold text-emerald-900 dark:text-accent" aria-live="polite">
        {count.toLocaleString("en-IN")} selected
      </span>
      <button
        onClick={onClear}
        className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-emerald-800 hover:bg-emerald-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 dark:text-emerald-100 dark:hover:bg-white/10"
      >
        <X className="h-3.5 w-3.5" /> Clear
      </button>
      <div className="ml-auto flex flex-wrap items-center gap-2">{children}</div>
    </div>
  );
}
