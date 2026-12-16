import { z } from "zod";
import { romeDateTimeToIso, addDaysKey, romeMidnightIso } from "@/lib/dates";
import type { PersonalEventInput } from "@/lib/data/types";
import { getTopic } from "@/lib/topics";

export const onboardingSchema = z.object({
  interests: z
    .array(z.string().refine((k) => !!getTopic(k), "Interesse non valido"))
    .min(1, "Scegli almeno un interesse"),
  homeLat: z.number().min(-90).max(90),
  homeLng: z.number().min(-180).max(180),
  homeLabel: z.string().trim().min(1, "Scegli una posizione").max(80),
  radiusKm: z.number().int().min(5).max(500),
  displayName: z
    .string()
    .trim()
    .max(60)
    .nullish()
    .transform((v) => (v ? v : null)),
});
export type OnboardingFormInput = z.input<typeof onboardingSchema>;

const dateKey = z.string().regex(/^\d{4}-\d{2}-\d{2}$/, "Data non valida");
const hm = z.string().regex(/^([01]\d|2[0-3]):[0-5]\d$/, "Ora non valida");

export const EVENT_COLORS = ["#a8d8ff", "#c4b5fd", "#86efac", "#fda4af", "#fcd34d"] as const;

export const eventFormSchema = z.object({
  title: z.string().trim().min(1, "Il titolo è obbligatorio").max(200),
  allDay: z.boolean(),
  date: dateKey,
  startTime: hm.optional(),
  endTime: hm.optional(),
  location: z.string().trim().max(300).nullish(),
  notes: z.string().trim().max(4000).nullish(),
  color: z.string().regex(/^#[0-9a-fA-F]{6}$/).nullish(),
});
export type EventFormInput = z.input<typeof eventFormSchema>;

/** Valida il form e lo converte in PersonalEventInput (ISO con offset Europe/Rome). */
export function buildEventInput(
  raw: unknown,
): { ok: true; value: Omit<PersonalEventInput, "source" | "sourceExternalId"> } | { ok: false; error: string } {
  const parsed = eventFormSchema.safeParse(raw);
  if (!parsed.success) return { ok: false, error: parsed.error.issues[0]?.message ?? "Dati non validi" };
  const f = parsed.data;
  if (Number.isNaN(Date.parse(`${f.date}T00:00:00Z`))) return { ok: false, error: "Data non valida" };
  let startsAt: string;
  let endsAt: string;
  if (f.allDay) {
    startsAt = romeMidnightIso(f.date);
    endsAt = new Date(Date.parse(romeMidnightIso(addDaysKey(f.date, 1))) - 1000).toISOString();
  } else {
    if (!f.startTime || !f.endTime) return { ok: false, error: "Indica orario di inizio e fine" };
    startsAt = romeDateTimeToIso(f.date, f.startTime);
    endsAt = romeDateTimeToIso(f.date, f.endTime);
    if (Date.parse(endsAt) < Date.parse(startsAt)) return { ok: false, error: "La fine non può precedere l'inizio" };
  }
  return {
    ok: true,
    value: {
      title: f.title,
      notes: f.notes || null,
      startsAt,
      endsAt,
      allDay: f.allDay,
      location: f.location || null,
      color: f.color ?? null,
    },
  };
}
