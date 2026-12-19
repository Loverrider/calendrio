/** Minuscolo, senza accenti né punteggiatura, spazi singoli: per confrontare nomi di fonti diverse. */
export function normalizeName(s: string): string {
  return s
    .normalize("NFD")
    .replace(/\p{M}+/gu, "")
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, " ")
    .trim();
}
