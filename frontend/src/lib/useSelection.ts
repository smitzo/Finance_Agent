import { useCallback, useEffect, useState } from "react";

/** Selected row ids for bulk actions; cleared whenever `resetKey` changes (new filters, new data set). */
export function useSelection(resetKey: string) {
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  useEffect(() => {
    setSelected(new Set());
  }, [resetKey]);
  const clear = useCallback(() => setSelected(new Set()), []);
  return { selected, setSelected, clear, ids: [...selected] };
}
