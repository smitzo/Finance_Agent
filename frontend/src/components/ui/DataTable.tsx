import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, ChevronsUpDown } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "./Button";
import { EmptyState, ErrorState, Skeleton } from "./States";

export type Column<T> = {
  key: string;
  header: ReactNode;
  render: (row: T) => ReactNode;
  /** Server sort key; enables a sortable header. */
  sortKey?: string;
  align?: "left" | "right" | "center";
  className?: string;
  /** Hide below the md breakpoint to keep small screens readable. */
  hideOnMobile?: boolean;
};

type Pagination = {
  total: number;
  limit: number;
  offset: number;
  onChange: (offset: number) => void;
};

type DataTableProps<T> = {
  columns: Column<T>[];
  rows: T[];
  getRowId: (row: T) => string;
  loading?: boolean;
  error?: string | null;
  onRetry?: () => void;
  empty?: ReactNode;
  onRowClick?: (row: T) => void;
  rowHref?: (row: T) => string | undefined;
  sort?: string;
  onSortChange?: (sort: string) => void;
  pagination?: Pagination;
  selectedId?: string | null;
  minWidth?: number;
  dense?: boolean;
};

const alignClass = { left: "text-left", right: "text-right", center: "text-center" };

export function DataTable<T>({
  columns,
  rows,
  getRowId,
  loading = false,
  error,
  onRetry,
  empty,
  onRowClick,
  rowHref,
  sort,
  onSortChange,
  pagination,
  selectedId,
  minWidth = 760,
  dense = false,
}: DataTableProps<T>) {
  const showSkeleton = loading && rows.length === 0;
  const cellPad = dense ? "px-4 py-2.5" : "px-4 py-3.5";

  function toggleSort(key: string) {
    if (!onSortChange) return;
    if (sort === key) onSortChange(`-${key}`);
    else if (sort === `-${key}`) onSortChange(key);
    else onSortChange(`-${key}`);
  }

  if (error && rows.length === 0) return <ErrorState message={error} onRetry={onRetry} />;

  const clickable = Boolean(onRowClick || rowHref);

  return (
    <div>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm" style={{ minWidth }}>
          <thead className="border-b border-slate-200 bg-slate-50/80 text-[11px] font-semibold uppercase tracking-[0.08em] text-slate-500 dark:border-white/10 dark:bg-white/[0.02] dark:text-zinc-400">
            <tr>
              {columns.map((column) => {
                const active = column.sortKey && (sort === column.sortKey || sort === `-${column.sortKey}`);
                const descending = sort === `-${column.sortKey}`;
                return (
                  <th
                    key={column.key}
                    scope="col"
                    aria-sort={active ? (descending ? "descending" : "ascending") : undefined}
                    className={`${cellPad} font-semibold ${alignClass[column.align ?? "left"]} ${column.hideOnMobile ? "hidden md:table-cell" : ""} ${column.className ?? ""}`}
                  >
                    {column.sortKey && onSortChange ? (
                      <button onClick={() => toggleSort(column.sortKey!)} className="inline-flex items-center gap-1 rounded uppercase hover:text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 dark:hover:text-white">
                        {column.header}
                        {active ? (descending ? <ArrowDown className="h-3 w-3" /> : <ArrowUp className="h-3 w-3" />) : <ChevronsUpDown className="h-3 w-3 opacity-50" />}
                      </button>
                    ) : (
                      column.header
                    )}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody className={loading && rows.length ? "opacity-60 transition-opacity" : ""}>
            {showSkeleton
              ? Array.from({ length: 6 }, (_, index) => (
                  <tr key={`skeleton-${index}`} className="border-t border-slate-100 dark:border-white/5">
                    {columns.map((column) => (
                      <td key={column.key} className={`${cellPad} ${column.hideOnMobile ? "hidden md:table-cell" : ""}`}>
                        <Skeleton className="h-4 w-full max-w-[140px]" />
                      </td>
                    ))}
                  </tr>
                ))
              : rows.map((row) => {
                  const id = getRowId(row);
                  const selected = selectedId === id;
                  return (
                    <tr
                      key={id}
                      onClick={() => {
                        if (onRowClick) onRowClick(row);
                        else if (rowHref) { const target = rowHref(row); if (target) window.location.hash = target; }
                      }}
                      onKeyDown={(event) => {
                        if (!clickable || event.target !== event.currentTarget) return;
                        if (event.key === "Enter" || event.key === " ") {
                          event.preventDefault();
                          if (onRowClick) onRowClick(row);
                          else if (rowHref) { const target = rowHref(row); if (target) window.location.hash = target; }
                        }
                      }}
                      tabIndex={clickable ? 0 : undefined}
                      className={`border-t border-slate-100 transition dark:border-white/5 ${clickable ? "cursor-pointer hover:bg-emerald-50/50 focus-visible:bg-emerald-50/60 focus-visible:outline-none dark:hover:bg-white/[0.035] dark:focus-visible:bg-white/[0.05]" : ""} ${selected ? "bg-emerald-50/70 dark:bg-white/[0.05]" : ""}`}
                    >
                      {columns.map((column) => (
                        <td key={column.key} className={`${cellPad} align-middle ${alignClass[column.align ?? "left"]} ${column.hideOnMobile ? "hidden md:table-cell" : ""} ${column.className ?? ""}`}>
                          {column.render(row)}
                        </td>
                      ))}
                    </tr>
                  );
                })}
          </tbody>
        </table>
        {!loading && !rows.length ? empty ?? <EmptyState title="Nothing here yet" /> : null}
      </div>
      {pagination && (pagination.total > 0 || pagination.offset > 0) ? <PaginationBar {...pagination} count={rows.length} /> : null}
    </div>
  );
}

function PaginationBar({ total, limit, offset, onChange, count }: Pagination & { count: number }) {
  const start = total === 0 ? 0 : offset + 1;
  const end = offset + count;
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 px-4 py-3 text-xs text-slate-500 dark:border-white/10 dark:text-zinc-400">
      <span className="tabular-nums">
        {start.toLocaleString("en-IN")}–{end.toLocaleString("en-IN")} of {total.toLocaleString("en-IN")}
      </span>
      <div className="flex items-center gap-1">
        <Button size="sm" variant="secondary" disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - limit))} icon={<ChevronLeft className="h-3.5 w-3.5" />}>Previous</Button>
        <Button size="sm" variant="secondary" disabled={end >= total} onClick={() => onChange(offset + limit)}>Next <ChevronRight className="h-3.5 w-3.5" /></Button>
      </div>
    </div>
  );
}
