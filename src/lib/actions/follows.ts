"use server";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { z } from "zod";
import { acceptSuggestion } from "@/lib/actions/suggestions";
import { collectAlertItems, computeAlerts, MAX_FOLLOWS } from "@/lib/alerts";
import { requireRepo } from "@/lib/auth";
import type { ActionResult, AlertsResponse, AttractionHit, Follow, FollowCategory, FollowInput, OnboardingPayload } from "@/lib/contracts";
import { getProvider } from "@/lib/events";
import { isMockMode } from "@/lib/env";
import { followInputParser, onboardingPayloadSchema } from "@/lib/schemas";
import { suggestFollows } from "@/lib/suggest";

const firstError = (e: z.ZodError) => e.issues[0]?.message ?? "Dati non validi";
const categorySchema = z.enum(["music", "sport", "arts", "film"]);
const querySchema = z.string().trim().min(2).max(60);
const alertIdSchema = z.string().min(1).max(200);
const idSchema = z.string().min(1).max(200);

/** Suggerimenti di nomi da seguire mentre l'utente scrive. query >= 2 caratteri, massimo 8 risultati. */
export async function searchAttractions(query: string, category: FollowCategory): Promise<AttractionHit[]> {
  const q = querySchema.safeParse(query);
  const c = categorySchema.safeParse(category);
  if (!q.success || !c.success) return [];
  await requireRepo();
  const provider = getProvider();
  // SUGGEST_SOURCES=off: solo il provider (nei test e2e il fixture, senza rete)
  if (process.env.SUGGEST_SOURCES === "off") return (await provider.searchAttractions({ keyword: q.data, category: c.data })).slice(0, 8);
  return suggestFollows({
    query: q.data,
    category: c.data,
    // in modalità demo solo le fonti pubbliche: i nomi del fixture sono inventati
    ticketmaster: isMockMode() ? undefined : (keyword) => provider.searchAttractions({ keyword, category: c.data }),
  });
}

/** Salva tutto l'onboarding e poi fa redirect("/"). In caso di errore ritorna { ok: false }. */
export async function completeOnboarding(input: OnboardingPayload): Promise<ActionResult> {
  const parsed = onboardingPayloadSchema.safeParse(input);
  if (!parsed.success) return { ok: false, error: firstError(parsed.error) };
  const repo = await requireRepo();
  await repo.completeOnboarding(parsed.data);
  revalidatePath("/", "layout");
  redirect("/");
}

export async function listFollows(): Promise<Follow[]> {
  const repo = await requireRepo();
  return repo.listFollows();
}

export async function addFollow(input: FollowInput): Promise<ActionResult> {
  const parsed = followInputParser.safeParse(input);
  if (!parsed.success) return { ok: false, error: firstError(parsed.error) };
  const repo = await requireRepo();
  const current = await repo.listFollows();
  const exists = current.some((f) => f.category === parsed.data.category && f.name.toLowerCase() === parsed.data.name.toLowerCase());
  if (!exists && current.length >= MAX_FOLLOWS) return { ok: false, error: `Puoi seguire al massimo ${MAX_FOLLOWS} nomi` };
  await repo.addFollow(parsed.data);
  revalidatePath("/", "layout");
  return { ok: true };
}

export async function removeFollow(id: string): Promise<ActionResult> {
  const parsed = idSchema.safeParse(id);
  if (!parsed.success) return { ok: false, error: "Elemento non valido" };
  const repo = await requireRepo();
  await repo.removeFollow(parsed.data);
  revalidatePath("/", "layout");
  return { ok: true };
}

/** Avvisi nuovi (non ancora aggiunti o scartati), ordinati per data. */
export async function getArtistAlerts(): Promise<AlertsResponse> {
  const repo = await requireRepo();
  const [profile, follows, states] = await Promise.all([repo.getProfile(), repo.listFollows(), repo.listAlertStates()]);
  if (!profile || profile.homeLat === null || profile.homeLng === null || !profile.onboardedAt || follows.length === 0) {
    return { alerts: [] };
  }
  return computeAlerts({
    provider: getProvider(),
    home: { lat: profile.homeLat, lng: profile.homeLng, radiusKm: profile.radiusKm },
    follows,
    handledIds: new Set(states.map((s) => s.alertId)),
  });
}

/** "added" crea l'evento nel calendario personale; "dismissed" lo nasconde per sempre. */
export async function respondToAlert(alertId: string, action: "added" | "dismissed"): Promise<ActionResult> {
  const id = alertIdSchema.safeParse(alertId);
  const act = z.enum(["added", "dismissed"]).safeParse(action);
  if (!id.success || !act.success) return { ok: false, error: "Richiesta non valida" };
  const repo = await requireRepo();

  if (act.data === "added") {
    const [profile, follows] = await Promise.all([repo.getProfile(), repo.listFollows()]);
    if (!profile || profile.homeLat === null || profile.homeLng === null) return { ok: false, error: "Imposta prima la tua zona" };
    // si ricalcola senza escludere gli stati né limitare: l'avviso potrebbe non essere nei primi 20
    const { items } = await collectAlertItems({
      provider: getProvider(),
      home: { lat: profile.homeLat, lng: profile.homeLng, radiusKm: profile.radiusKm },
      follows,
      limit: Number.POSITIVE_INFINITY,
    });
    const item = items.find((i) => i.alert.id === id.data);
    if (!item) return { ok: false, error: "Questo evento non è più disponibile" };
    const { event } = item;
    await acceptSuggestion({
      id: event.id,
      source: event.source,
      title: event.title.slice(0, 300),
      startsAt: event.startsAt,
      allDay: event.allDay,
      venueName: event.venueName,
      city: event.city,
      url: event.url,
      primaryTopic: event.topicKeys[0] ?? null,
    });
  }

  await repo.setAlertState(id.data, act.data);
  revalidatePath("/", "layout");
  return { ok: true };
}
