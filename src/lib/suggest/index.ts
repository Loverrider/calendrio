import "server-only";
import type { AttractionHit, FollowCategory } from "@/lib/contracts";
import { searchDeezer } from "./deezer";
import { mergeHits } from "./merge";
import { searchPlayers, searchTeams } from "./thesportsdb";
import { searchWikipedia } from "./wikipedia";

export { safeImageUrl } from "./image-url";

export interface SuggestInput {
  query: string;
  category: FollowCategory;
  /** Risultati Ticketmaster (solo in modalità reale): gli unici con un id utilizzabile per gli avvisi. */
  ticketmaster?: (query: string) => Promise<AttractionHit[]>;
  fetchImpl?: typeof fetch;
}

function settle(results: PromiseSettledResult<AttractionHit[]>[]): AttractionHit[] {
  return results.flatMap((r) => (r.status === "fulfilled" ? r.value : []));
}

/** Suggerimenti da fonti pubbliche (+ Ticketmaster se passato), uniti, ordinati, massimo 8. Non lancia mai. */
export async function suggestFollows({ query, category, ticketmaster, fetchImpl = fetch }: SuggestInput): Promise<AttractionHit[]> {
  const tm = Promise.resolve().then(() => (ticketmaster ? ticketmaster(query) : []));
  const sources: Promise<AttractionHit[]>[] = [tm];
  if (category === "music") sources.push(searchDeezer(query, fetchImpl));
  else if (category === "sport") sources.push(searchTeams(query, fetchImpl), searchPlayers(query, fetchImpl), searchWikipedia(query, category, fetchImpl));
  else sources.push(searchWikipedia(query, category, fetchImpl));

  return mergeHits(settle(await Promise.allSettled(sources)), query, category);
}
