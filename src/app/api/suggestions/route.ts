import { NextResponse, type NextRequest } from "next/server";
import { z } from "zod";
import { requireRepo, UnauthorizedError } from "@/lib/auth";
import { addDaysKey, eachDayKey } from "@/lib/dates";
import { getProvider } from "@/lib/events";
import type { ProviderResult, SuggestionsResponse } from "@/lib/events/types";
import { computeDensity, rankSuggestions } from "@/lib/ranking";

export const dynamic = "force-dynamic";

const key = z.string().regex(/^\d{4}-\d{2}-\d{2}$/);
const querySchema = z.object({ from: key, to: key });
const HEADERS = { "Cache-Control": "private, no-store" };

const json = (body: unknown, status = 200) => NextResponse.json(body, { status, headers: HEADERS });

export async function GET(request: NextRequest) {
  const sp = request.nextUrl.searchParams;
  const parsed = querySchema.safeParse({ from: sp.get("from"), to: sp.get("to") });
  if (!parsed.success) return json({ error: "Parametri from/to non validi (YYYY-MM-DD)" }, 400);
  const { from, to } = parsed.data;
  const valid = (k: string) => !Number.isNaN(Date.parse(`${k}T00:00:00Z`)) && new Date(`${k}T00:00:00Z`).toISOString().slice(0, 10) === k;
  if (!valid(from) || !valid(to)) return json({ error: "Data non valida" }, 400);
  if (to < from) return json({ error: "to deve essere >= from" }, 400);
  if (eachDayKey(from, to).length > 62) return json({ error: "Intervallo massimo 62 giorni" }, 400);

  let repo;
  try {
    repo = await requireRepo();
  } catch (e) {
    if (e instanceof UnauthorizedError) return json({ error: "unauthorized" }, 401);
    throw e;
  }

  const profile = await repo.getProfile();
  if (!profile || profile.homeLat === null || profile.homeLng === null || !profile.onboardedAt) {
    return json({ error: "not_onboarded" }, 409);
  }

  const now = new Date();
  // margine di un giorno per i fusi: i filtri precisi sono in rankSuggestions
  const rangeFrom = new Date(`${addDaysKey(from, -1)}T00:00:00Z`);
  const rangeTo = new Date(`${addDaysKey(to, 2)}T00:00:00Z`);
  const [personalEvents, feedback] = await Promise.all([
    repo.listEvents(rangeFrom.toISOString(), rangeTo.toISOString()),
    repo.listFeedback(50),
  ]);

  let events: ProviderResult["events"] = [];
  let warning: ProviderResult["warning"];
  if (computeDensity(feedback, now).level !== "paused") {
    const result = await getProvider().search({
      lat: profile.homeLat,
      lng: profile.homeLng,
      radiusKm: profile.radiusKm,
      from: new Date(`${from}T00:00:00Z`),
      to: new Date(`${to}T00:00:00Z`),
      topicKeys: profile.interests,
    });
    events = result.events;
    warning = result.warning;
  }

  const { days, density } = rankSuggestions({ events, profile, personalEvents, feedback, now, fromKey: from, toKey: to });
  const body: SuggestionsResponse = { days, density, ...(warning ? { warning } : {}) };
  return json(body);
}
