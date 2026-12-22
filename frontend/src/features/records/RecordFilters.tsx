import { FilterX } from "lucide-react";
import { useEffect, useState } from "react";
import { Button } from "../../components/ui/Button";
import { FilterDate, FilterSelect, SearchInput, Toolbar } from "../../components/ui/Toolbar";
import { humanize } from "../../lib/format";
import { replaceParams } from "../../lib/router";
import { useAsync, useDebounced } from "../../lib/useAsync";
import { useCarrierOptions } from "../../lib/useCarriers";
import { useSelection } from "../../lib/useSelection";
import type { Carrier, Page, RecordQuery } from "../../types";

const empty = { q: "", carrier: "", status: "", from: "", to: "" };
const limit = 50;

export function useRecordList<T>(params: URLSearchParams, load: (query: RecordQuery) => Promise<Page<T>>) {
  const [filters, setFilters] = useState(() => ({
    q: params.get("q") ?? "", carrier: params.get("carrier") ?? "", status: params.get("status") ?? "",
    from: params.get("from") ?? "", to: params.get("to") ?? "",
  }));
  const carriers = useCarrierOptions();
  const { carrier, status, from, to } = filters;
  const q = useDebounced(filters.q);
  const key = JSON.stringify([q, carrier, status, from, to]);
  const selection = useSelection(key);
  // Ignore the previous offset immediately so a filter change only requests page one.
  const [position, setPosition] = useState<{ key: string; offset: number } | null>(null);
  const offset = position?.key === key ? position.offset : 0;

  useEffect(() => {
    setPosition(null);
    replaceParams({ q, carrier, status, from, to });
  }, [q, carrier, status, from, to]);

  const page = useAsync(() => load({ q, carrier_id: carrier, status, date_from: from, date_to: to, limit, offset }), [key, offset]);
  const pagination = page.data ? {
    total: page.data.total, limit, offset,
    onChange: (next: number) => setPosition({ key, offset: next }),
  } : undefined;
  const filtered = Boolean(q || carrier || status || from || to);
  return { page, selection, pagination, debouncedQ: q, toolbar: { filters, setFilters, filtered, carriers } };
}

type Props = {
  filters: typeof empty;
  setFilters: (filters: typeof empty) => void;
  filtered: boolean;
  carriers: Carrier[];
  placeholder: string;
  statuses: string[];
  fromLabel: string;
};

export function RecordFilters({ filters, setFilters, filtered, carriers, placeholder, statuses, fromLabel }: Props) {
  const change = (field: keyof typeof empty) => (value: string) => setFilters({ ...filters, [field]: value });
  return (
    <Toolbar>
      <SearchInput value={filters.q} onChange={change("q")} placeholder={placeholder} className="lg:max-w-sm" />
      <FilterSelect label="Carrier" value={filters.carrier} onChange={change("carrier")}>
        <option value="">All carriers</option>
        {carriers.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
      </FilterSelect>
      <FilterSelect label="Status" value={filters.status} onChange={change("status")}>
        <option value="">All statuses</option>
        {statuses.map((item) => <option key={item} value={item}>{humanize(item)}</option>)}
      </FilterSelect>
      <FilterDate label={fromLabel} value={filters.from} onChange={change("from")} />
      <FilterDate label="To" value={filters.to} onChange={change("to")} />
      {filtered ? <Button variant="ghost" size="sm" icon={<FilterX className="h-3.5 w-3.5" />} onClick={() => setFilters(empty)}>Clear</Button> : null}
    </Toolbar>
  );
}
