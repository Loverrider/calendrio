import "server-only";
import { z } from "zod";
import type { AttractionHit } from "@/lib/contracts";
import { getJson } from "./http";
import { safeImageUrl } from "./image-url";

/** Chiave pubblica di test di TheSportsDB; si può sostituire con una propria. */
const apiKey = () => process.env.THESPORTSDB_API_KEY || "123";
const base = () => `https://www.thesportsdb.com/api/v1/json/${encodeURIComponent(apiKey())}`;

const str = z.string().nullish();
const teamsResponse = z.object({ teams: z.array(z.unknown()).nullable().optional() });
const team = z.object({ idTeam: str, strTeam: z.string(), strSport: str, strLeague: str, strBadge: str });
const playersResponse = z.object({ player: z.array(z.unknown()).nullable().optional() });
const player = z.object({ idPlayer: str, strPlayer: z.string(), strSport: str, strTeam: str, strThumb: str, strCutout: str });

const SPORT_IT: Record<string, string> = {
  Soccer: "Calcio",
  Basketball: "Basket",
  Volleyball: "Pallavolo",
  Motorsport: "Motori",
  "Ice Hockey": "Hockey su ghiaccio",
  Rugby: "Rugby",
  Tennis: "Tennis",
};
const sportIt = (s: string | null | undefined) => (s ? (SPORT_IT[s] ?? s) : null);
const join = (...parts: (string | null | undefined)[]) => parts.filter((p) => p && p.trim()).join(" · ") || null;

export function mapTeams(json: unknown): AttractionHit[] {
  const parsed = teamsResponse.safeParse(json);
  if (!parsed.success) return [];
  const out: AttractionHit[] = [];
  for (const raw of parsed.data.teams ?? []) {
    const r = team.safeParse(raw);
    const name = r.success ? r.data.strTeam.trim() : "";
    if (!r.success || !name) continue;
    out.push({
      id: null,
      name,
      imageUrl: safeImageUrl(r.data.strBadge),
      subtitle: join(sportIt(r.data.strSport), r.data.strLeague),
      kind: "team",
      source: "thesportsdb",
    });
  }
  return out;
}

export function mapPlayers(json: unknown): AttractionHit[] {
  const parsed = playersResponse.safeParse(json);
  if (!parsed.success) return [];
  const out: AttractionHit[] = [];
  for (const raw of parsed.data.player ?? []) {
    const r = player.safeParse(raw);
    const name = r.success ? r.data.strPlayer.trim() : "";
    if (!r.success || !name) continue;
    out.push({
      id: null,
      name,
      imageUrl: safeImageUrl(r.data.strThumb) ?? safeImageUrl(r.data.strCutout),
      subtitle: join(sportIt(r.data.strSport), r.data.strTeam),
      kind: "athlete",
      source: "thesportsdb",
    });
  }
  return out;
}

export async function searchTeams(query: string, fetchImpl: typeof fetch): Promise<AttractionHit[]> {
  const json = await getJson(`${base()}/searchteams.php?${new URLSearchParams({ t: query })}`, teamsResponse, fetchImpl);
  return json ? mapTeams(json) : [];
}

export async function searchPlayers(query: string, fetchImpl: typeof fetch): Promise<AttractionHit[]> {
  const json = await getJson(`${base()}/searchplayers.php?${new URLSearchParams({ p: query })}`, playersResponse, fetchImpl);
  return json ? mapPlayers(json) : [];
}
