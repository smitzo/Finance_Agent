import type { Contract, RateRow, Shipment } from "../types";

/** Slabs written in whole kilos ("0-99", "100-249") leave fractions between them. */
const SLAB_GAP_KG = 1;

const startOf = (row: RateRow) => row.min_weight_kg ?? 0;

/** Weight by size, when the contract charges it and the shipment's volume is recorded. */
export function volumetricWeight(shipment: Shipment | null, contract: Contract | null): number {
  if (!shipment?.volume_m3 || !contract?.volumetric_divisor) return 0;
  return Math.round((shipment.volume_m3 * 1e8) / contract.volumetric_divisor) / 100;
}

/** The weight that decides the slab: the whole shipment, or the bill when no shipment is known. Mirrors the audit. */
export function slabWeight(shipment: Shipment | null, contract: Contract | null, billedWeight: number | null): number {
  return Math.max(actualWeight(shipment, billedWeight), volumetricWeight(shipment, contract));
}

function actualWeight(shipment: Shipment | null, billedWeight: number | null): number {
  const delivered = shipment?.delivered_weight_kg ?? 0;
  if (delivered && shipment?.status === "delivered") return delivered;
  return Math.max(delivered, shipment?.total_weight_kg ?? 0) || billedWeight || 0;
}

/** The lane's rate row covering a weight, or null when no slab does. Mirrors pick_rate_row in the audit. */
export function pickRateRow(rows: RateRow[], weight: number): RateRow | null {
  const ordered = [...rows].sort((a, b) => startOf(a) - startOf(b));
  const reached = ordered.filter((row) => startOf(row) <= weight).length;
  if (!reached) return ordered.length === 1 ? ordered[0] : null;
  const row = ordered[reached - 1];
  if (row.max_weight_kg == null || weight <= row.max_weight_kg) return row;
  const next = ordered[reached];
  return next && startOf(next) - row.max_weight_kg <= SLAB_GAP_KG ? row : null;
}

export function weightRange(row: RateRow): string | null {
  if (row.min_weight_kg == null && row.max_weight_kg == null) return null;
  return row.max_weight_kg != null ? `${startOf(row)}–${row.max_weight_kg} kg` : `${startOf(row)} kg and above`;
}

/** Why a rate card's repeated lanes cannot be used, or null. The API applies the same rules. */
export function slabProblem(rows: RateRow[]): string | null {
  const lanes = new Map<string, RateRow[]>();
  for (const row of rows) {
    const lane = row.lane.trim().toUpperCase();
    if (lane) lanes.set(lane, [...(lanes.get(lane) ?? []), row]);
  }
  for (const [lane, slabs] of lanes) {
    if (slabs.length === 1) continue;
    if (slabs.some((row) => row.unit === "FTL")) return `Truckload lane ${lane} appears twice.`;
    slabs.sort((a, b) => startOf(a) - startOf(b));
    for (let index = 1; index < slabs.length; index += 1) {
      const start = startOf(slabs[index]);
      const previous = slabs[index - 1];
      if (start === startOf(previous)) return `Lane ${lane} appears twice. Give each row its own starting weight.`;
      if (previous.max_weight_kg != null && previous.max_weight_kg > start) return `Lane ${lane}: weight slabs overlap at ${start} kg.`;
    }
  }
  return null;
}
