import type { AgreedCharge, Contract, ExtraCharge, ExtraService, Shipment } from "../types";

export const EXTRA_SERVICES: ExtraService[] = ["pickup", "delivery", "loading", "unloading", "docket", "detention", "toll", "insurance"];

export const EXTRA_LABELS: Record<ExtraService | "other", string> = {
  pickup: "Pickup",
  delivery: "Door delivery",
  loading: "Loading",
  unloading: "Unloading",
  docket: "Docket / LR fee",
  detention: "Detention",
  toll: "Toll",
  insurance: "Insurance",
  other: "Other",
};

export const extraTotal = (extras: Array<{ amount: number | null }> | null | undefined) =>
  (extras ?? []).reduce((sum, extra) => sum + (extra.amount ?? 0), 0);

/** Extras a contract makes payable on a shipment: those that always apply and those it recorded. */
export function payableExtras(contract: Contract | null, shipment: Shipment | null): ExtraCharge[] {
  return (contract?.extra_charges ?? [])
    .filter((term: AgreedCharge) => term.always || shipment?.extra_services?.includes(term.type))
    .map(({ type, amount }) => ({ type, amount }));
}

/** Reads "pickup:150; loading:200" from a CSV cell, or the API's own list from JSON. Null when unreadable. */
export function parseExtras(value: unknown): ExtraCharge[] | null {
  if (value == null || value === "") return [];
  const entries = Array.isArray(value)
    ? value.map((item) => [String(item?.type ?? ""), item?.amount] as const)
    : String(value).split(";").filter((part) => part.trim()).map((part) => {
      const [type, amount] = part.split(":");
      return [type, amount?.replace(/[₹,\s]/g, "")] as const;
    });
  const extras = entries.map(([type, amount]) => ({ type: type.trim().toLowerCase() as ExtraCharge["type"], amount: Number(amount) }));
  return extras.every((extra) => extra.type in EXTRA_LABELS && extra.amount > 0) ? extras : null;
}
