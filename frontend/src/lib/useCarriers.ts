import { useEffect, useState } from "react";
import type { Carrier } from "../types";
import { api } from "./api";

/** Carriers for filter dropdowns, loaded once per page. */
export function useCarrierOptions(): Carrier[] {
  const [carriers, setCarriers] = useState<Carrier[]>([]);
  useEffect(() => {
    let live = true;
    api.carriers({ limit: 500 }).then((page) => live && setCarriers(page.items)).catch(() => live && setCarriers([]));
    return () => {
      live = false;
    };
  }, []);
  return carriers;
}
