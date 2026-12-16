"use server";
import { revalidatePath } from "next/cache";
import { z } from "zod";
import { requireRepo } from "@/lib/auth";
import { localDateKey, romeMidnightIso } from "@/lib/dates";
import type { PersonalEvent } from "@/lib/data/types";
import type { Suggestion } from "@/lib/ranking";

const acceptSchema = z.object({
  id: z.string().min(1).max(200),
  source: z.enum(["ticketmaster", "fixture"]),
  title: z.string().min(1).max(300),
  startsAt: z.string().refine((s) => !Number.isNaN(Date.parse(s)), "startsAt non valido"),
  allDay: z.boolean(),
  venueName: z.string().max(300).nullable(),
  city: z.string().max(200).nullable(),
  url: z.string().max(2000).nullable(),
  primaryTopic: z.string().max(100).nullable(),
});

const dismissSchema = z.object({
  id: z.string().min(1).max(200),
  source: z.enum(["ticketmaster", "fixture"]),
  primaryTopic: z.string().max(100).nullable(),
});

export type AcceptInput = Pick<
  Suggestion,
  "id" | "source" | "title" | "startsAt" | "allDay" | "venueName" | "city" | "url" | "primaryTopic"
>;

/** Crea l'evento personale dal suggerimento. Ritorna null se già presente. */
export async function acceptSuggestion(s: AcceptInput): Promise<PersonalEvent | null> {
  const v = acceptSchema.parse(s);
  const repo = await requireRepo();
  const start = new Date(v.startsAt);
  let endsAt: string;
  if (v.allDay) {
    const dayKey = localDateKey(start);
    const [y, m, d] = dayKey.split("-").map(Number);
    const next = new Date(Date.UTC(y, m - 1, d + 1)).toISOString().slice(0, 10);
    endsAt = new Date(Date.parse(romeMidnightIso(next)) - 1000).toISOString();
  } else {
    endsAt = new Date(start.getTime() + 2 * 3_600_000).toISOString();
  }
  const location = [v.venueName, v.city].filter(Boolean).join(", ") || null;
  let created: PersonalEvent | null = null;
  try {
    created = await repo.createEvent({
      title: v.title,
      notes: v.url,
      startsAt: v.startsAt,
      endsAt,
      allDay: v.allDay,
      location,
      color: null,
      source: v.source,
      sourceExternalId: v.id,
    });
  } catch {
    // vincolo di unicità: l'evento è già nel calendario
  }
  await repo.addFeedback({ source: v.source, externalId: v.id, action: "accepted", topicKey: v.primaryTopic });
  revalidatePath("/");
  return created;
}

export async function dismissSuggestion(input: { source: "ticketmaster" | "fixture"; id: string; primaryTopic: string | null }) {
  const v = dismissSchema.parse(input);
  const repo = await requireRepo();
  await repo.addFeedback({ source: v.source, externalId: v.id, action: "dismissed", topicKey: v.primaryTopic });
  revalidatePath("/");
}

export async function resumeSuggestions() {
  const repo = await requireRepo();
  await repo.resetFeedback();
  revalidatePath("/");
}
