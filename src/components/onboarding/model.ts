import { format, subYears } from "date-fns";
import type { FollowCategory } from "@/lib/contracts";
import { FOLLOW_CATEGORIES } from "@/lib/contracts";
import { TOPICS } from "@/lib/topics";

export const MIN_AGE = 14;
export const MAX_FOLLOWS = 30;
export const MIN_BIRTH_DATE = "1900-01-01";

export interface WhoData {
  firstName: string;
  lastName: string;
  birthDate: string;
}
export type WhoErrors = Partial<Record<keyof WhoData, string>>;

const ymd = (d: Date) => format(d, "yyyy-MM-dd");

/** Data di nascita massima accettata (oggi meno 14 anni), 'YYYY-MM-DD'. */
export function maxBirthDate(now: Date = new Date()): string {
  return ymd(subYears(now, MIN_AGE));
}

export function validateWho(d: WhoData, now: Date = new Date()): WhoErrors {
  const errors: WhoErrors = {};
  if (!d.firstName.trim()) errors.firstName = "Inserisci il tuo nome.";
  if (!d.lastName.trim()) errors.lastName = "Inserisci il tuo cognome.";
  if (!d.birthDate) errors.birthDate = "Inserisci la data di nascita.";
  else if (!/^\d{4}-\d{2}-\d{2}$/.test(d.birthDate) || d.birthDate < MIN_BIRTH_DATE) errors.birthDate = "Controlla la data di nascita.";
  else if (d.birthDate > ymd(now)) errors.birthDate = "La data non può essere nel futuro.";
  else if (d.birthDate > maxBirthDate(now)) errors.birthDate = "Devi avere almeno 14 anni.";
  return errors;
}

export type StepId = { kind: "who" } | { kind: "interests" } | { kind: "chapter"; key: string } | { kind: "where" };

/** Categorie scelte che hanno sottogeneri (quindi un capitolo), nell'ordine di TOPICS. */
export function chapterKeys(roots: string[]): string[] {
  return TOPICS.filter((t) => roots.includes(t.key) && (t.children?.length ?? 0) > 0).map((t) => t.key);
}

export function buildSteps(roots: string[]): StepId[] {
  return [{ kind: "who" }, { kind: "interests" }, ...chapterKeys(roots).map((key) => ({ kind: "chapter" as const, key })), { kind: "where" }];
}

export function isFollowCategory(key: string): key is FollowCategory {
  return (FOLLOW_CATEGORIES as readonly string[]).includes(key);
}

export const CATEGORY_EXAMPLES: Record<string, string> = {
  music: "Concerti, festival, club",
  arts: "Mostre, teatro, danza, comici",
  sport: "Partite, gare, tornei",
  film: "Festival e rassegne",
  family: "Spettacoli per bambini",
};

export const CHAPTER_COPY: Record<string, { title: string; followTitle: string }> = {
  music: { title: "Che musica ascolti?", followTitle: "Quali artisti vuoi seguire?" },
  arts: { title: "Che tipo di spettacoli ti piacciono?", followTitle: "Artisti, compagnie o comici da seguire?" },
  sport: { title: "Quali sport segui?", followTitle: "Quali squadre o atleti vuoi seguire?" },
  film: { title: "Che cinema ti interessa?", followTitle: "Festival o rassegne da seguire?" },
};
