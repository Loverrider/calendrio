/**
 * Contratto condiviso tra dati/server e interfaccia per:
 * onboarding (dati personali, interessi, zona) e "segui" (artisti, squadre, ...) con avvisi.
 * Cambiare queste forme solo d'accordo tra i due lati.
 */

/** Categorie che hanno un capitolo "chi vuoi seguire". "family" non ne ha. */
export type FollowCategory = "music" | "sport" | "arts" | "film";
export const FOLLOW_CATEGORIES: readonly FollowCategory[] = ["music", "sport", "arts", "film"] as const;

/** Tipo di chi si segue: decide la forma dell'immagine (cerchio per persone, quadrato per stemmi). */
export type FollowKind = "artist" | "team" | "athlete" | "other";
export const FOLLOW_KINDS: readonly FollowKind[] = ["artist", "team", "athlete", "other"] as const;

/** Tipo predefinito di chi si segue in una categoria (aggiunta manuale, risultati senza tipo). */
export function defaultKindFor(category: FollowCategory): FollowKind {
  return category === "music" ? "artist" : category === "sport" ? "team" : "other";
}

export interface FollowInput {
  category: FollowCategory;
  /** Nome scritto dall'utente o scelto dai suggerimenti, 1–80 caratteri. */
  name: string;
  /** ID "attraction" di Ticketmaster se scelto dai suggerimenti, altrimenti null. */
  externalId: string | null;
  /** Foto o stemma (https, host consentiti da safeImageUrl), altrimenti null. */
  imageUrl: string | null;
  /** Riga sotto il nome, es. "Artista · 4,1 Mln fan" (massimo 80 caratteri). */
  subtitle: string | null;
  kind: FollowKind;
}

export interface Follow extends FollowInput {
  id: string;
  createdAt: string;
}

/** Un suggerimento mentre l'utente scrive il nome di chi seguire. */
export interface AttractionHit {
  /** ID "attraction" di Ticketmaster, altrimenti null (le altre fonti non hanno un id utilizzabile per gli avvisi). */
  id: string | null;
  name: string;
  imageUrl: string | null;
  subtitle: string | null;
  kind: FollowKind;
  source: "ticketmaster" | "deezer" | "thesportsdb" | "wikipedia" | "fixture";
  /** Fan su Deezer (solo musica): chi ne ha di più compare prima. */
  fans?: number;
}

/** Un evento di qualcuno che l'utente segue, entro il suo raggio, non ancora visto. */
export interface ArtistAlert {
  /** `${source}:${externalId}` dell'evento: chiave stabile per segnarlo come gestito. */
  id: string;
  followId: string;
  followName: string;
  /** Foto o stemma di chi si segue. */
  followImageUrl: string | null;
  followKind: FollowKind;
  category: FollowCategory;
  eventTitle: string;
  /** ISO con offset. */
  startsAt: string;
  allDay: boolean;
  /** 'YYYY-MM-DD' Europe/Rome. */
  localDate: string;
  venueName: string | null;
  city: string | null;
  url: string | null;
  imageUrl: string | null;
  /** Distanza dalla posizione dell'utente, arrotondata al km. */
  distanceKm: number;
}

export interface AlertsResponse {
  alerts: ArtistAlert[];
  warning?: "missing_api_key" | "rate_limited" | "provider_error";
}

/** Tutto ciò che l'onboarding raccoglie, inviato in un'unica volta alla fine. */
export interface OnboardingPayload {
  firstName: string;
  lastName: string;
  /** 'YYYY-MM-DD'; età minima 14 anni. */
  birthDate: string;
  /** Chiavi di src/lib/topics.ts: radici scelte + sottogeneri scelti. */
  interests: string[];
  homeLat: number;
  homeLng: number;
  homeLabel: string;
  /** 5–500 km. */
  radiusKm: number;
  /** Massimo 30 in totale. */
  follows: FollowInput[];
}

export type ActionResult = { ok: true } | { ok: false; error: string };
