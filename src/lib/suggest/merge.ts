import type { AttractionHit, FollowCategory } from "@/lib/contracts";
import { normalizeName } from "./normalize";

export const MAX_SUGGESTIONS = 8;

/** Fonte preferita per immagine e dettagli, per categoria. */
const PREFERRED: Partial<Record<FollowCategory, AttractionHit["source"]>> = { music: "deezer", sport: "thesportsdb" };

/**
 * Unisce i risultati di più fonti: stesso nome normalizzato = un solo risultato, con l'id Ticketmaster,
 * l'immagine migliore e un sottotitolo. Ordine: corrispondenza esatta, poi inizia con la ricerca, poi il resto
 * (stabile rispetto all'ordine di arrivo); per la musica prima i nomi che corrispondono, ordinati per fan. Massimo 8.
 */
export function mergeHits(hits: AttractionHit[], query: string, category: FollowCategory): AttractionHit[] {
  const preferred = PREFERRED[category];
  const groups = new Map<string, AttractionHit[]>();
  for (const h of hits) {
    let key = normalizeName(h.name);
    if (!key) continue;
    // due pagine Wikipedia con lo stesso nome ma sottotitoli diversi ("Zelig" film / programma) restano distinte
    const clash = (g: AttractionHit[] | undefined) =>
      h.source === "wikipedia" && g?.some((o) => o.source === "wikipedia" && normalizeName(o.subtitle ?? "") !== normalizeName(h.subtitle ?? ""));
    if (clash(groups.get(key))) key = `${key}\u0000${normalizeName(h.subtitle ?? "")}`;
    const g = groups.get(key);
    if (g) g.push(h);
    else groups.set(key, [h]);
  }

  const merged: AttractionHit[] = [];
  for (const group of groups.values()) {
    // la fonte preferita passa avanti: da lei vengono nome, immagine, sottotitolo e tipo
    const ordered = [...group].sort((a, b) => Number(b.source === preferred) - Number(a.source === preferred));
    const main = ordered[0];
    const withImage = ordered.find((h) => h.imageUrl);
    const tm = group.find((h) => h.id);
    const fans = Math.max(0, ...group.map((h) => h.fans ?? 0));
    merged.push({
      id: tm?.id ?? null,
      name: main.name,
      imageUrl: withImage?.imageUrl ?? null,
      subtitle: ordered.find((h) => h.subtitle)?.subtitle ?? null,
      kind: main.kind,
      source: withImage?.source ?? main.source,
      ...(fans > 0 ? { fans } : {}),
    });
  }

  const q = normalizeName(query);
  const rank = (h: AttractionHit) => {
    const n = normalizeName(h.name);
    if (n === q) return 0;
    if (n.startsWith(q)) return 1;
    // una parola del nome inizia con il testo cercato ("inter" → "Football Club Internazionale Milano")
    if (n.split(" ").some((w) => w.startsWith(q))) return 2;
    return 3;
  };

  // Musica: prima i nomi che corrispondono alla ricerca, e tra questi chi ha più fan.
  // Gli artisti "simili" che Deezer aggiunge (altro nome) vengono dopo; se nessun nome
  // corrisponde (ricerca scritta male, "simbaru") decide solo il numero di fan.
  const tokens = q.split(" ").filter(Boolean);
  const compactQ = q.replace(/ /g, "");
  const matches = (h: AttractionHit) => {
    const n = normalizeName(h.name);
    const words = n.split(" ");
    return tokens.every((t) => words.some((w) => w.startsWith(t))) || n.replace(/ /g, "").startsWith(compactQ);
  };
  const byFans = category === "music";

  return merged
    .map((h, i) => ({ h, i, r: rank(h), m: byFans && !matches(h) ? 1 : 0, f: byFans ? (h.fans ?? 0) : 0 }))
    .sort((a, b) => a.m - b.m || b.f - a.f || a.r - b.r || a.i - b.i)
    .map((x) => x.h)
    .slice(0, MAX_SUGGESTIONS);
}
