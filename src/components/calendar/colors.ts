import { EVENT_COLORS } from "@/lib/schemas";

const NAMES = ["Blu", "Terracotta", "Verde", "Rosa", "Ocra"] as const;

export const EVENT_PALETTE = EVENT_COLORS.map((value, i) => ({ value: value as string, name: NAMES[i] }));

/** Colore di eventi senza colore proprio (aggiunti da Orbit). */
export const NEUTRAL_COLOR = "#736D66";

const LEGACY: Record<string, string> = {
  "#a8d8ff": "#3D6FA6",
  "#c4b5fd": "#B85C38",
  "#86efac": "#4C8055",
  "#fda4af": "#C2566E",
  "#fcd34d": "#A0711A",
};

/** Colore da mostrare: mappa i vecchi pastelli (pensati per il tema notte) sulla palette leggibile su chiaro. */
export function displayColor(hex: string | null): string {
  if (!hex) return NEUTRAL_COLOR;
  return LEGACY[hex.toLowerCase()] ?? hex;
}
