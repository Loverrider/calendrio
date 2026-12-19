import { z } from "zod";
import { FOLLOW_CATEGORIES, FOLLOW_KINDS, type FollowCategory, type FollowKind, type OnboardingPayload } from "@/lib/contracts";
import { romeDateTimeToIso, addDaysKey, romeMidnightIso, localDateKey } from "@/lib/dates";
import type { PersonalEventInput } from "@/lib/data/types";
import { safeImageUrl } from "@/lib/suggest/image-url";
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

const NAME_RE = /^[\p{L}\p{M}][\p{L}\p{M} '’-]*$/u;
const personName = (label: string) =>
  z
    .string(`${label} non valido`)
    .trim()
    .min(1, `${label} è obbligatorio`)
    .max(60, `${label} è troppo lungo (massimo 60 caratteri)`)
    .regex(NAME_RE, `${label}: usa solo lettere, spazi, apostrofi e trattini`);

export const MIN_AGE = 14;
export const MAX_AGE = 110;

/** Età in anni compiuti alla data `todayKey` (entrambe 'YYYY-MM-DD'). */
export function ageOn(birthKey: string, todayKey: string): number {
  const [by, bm, bd] = birthKey.split("-").map(Number);
  const [ty, tm, td] = todayKey.split("-").map(Number);
  return ty - by - (tm < bm || (tm === bm && td < bd) ? 1 : 0);
}

const birthDateSchema = z
  .string("Data di nascita non valida")
  .regex(/^\d{4}-\d{2}-\d{2}$/, "Data di nascita non valida")
  .superRefine((v, ctx) => {
    const [y, m, d] = v.split("-").map(Number);
    const parsed = new Date(Date.UTC(y, m - 1, d));
    if (parsed.getUTCFullYear() !== y || parsed.getUTCMonth() !== m - 1 || parsed.getUTCDate() !== d) {
      ctx.addIssue({ code: "custom", message: "Data di nascita non valida" });
      return;
    }
    const today = localDateKey(new Date());
    if (v > today) {
      ctx.addIssue({ code: "custom", message: "La data di nascita non può essere nel futuro" });
      return;
    }
    const age = ageOn(v, today);
    if (age < MIN_AGE) ctx.addIssue({ code: "custom", message: `Devi avere almeno ${MIN_AGE} anni` });
    else if (age > MAX_AGE) ctx.addIssue({ code: "custom", message: "Data di nascita non valida" });
  });

/** Valide: aggiunge la radice mancante di ogni sottogenere, senza duplicati. */
const interestsSchema = z
  .array(z.string().refine((k) => !!getTopic(k), "Interesse non valido"), "Scegli almeno un interesse")
  .min(1, "Scegli almeno un interesse")
  .transform((keys) => {
    const out = new Set<string>();
    for (const k of keys) {
      out.add(k.split(".")[0]);
      out.add(k);
    }
    return [...out];
  });

const followInputSchema = z.object({
  category: z.enum(FOLLOW_CATEGORIES as readonly [FollowCategory, ...FollowCategory[]], "Categoria non valida"),
  name: z.string("Nome non valido").trim().min(1, "Il nome è obbligatorio").max(80, "Il nome è troppo lungo (massimo 80 caratteri)"),
  externalId: z.string().max(64, "Identificativo non valido").nullable(),
  // un'immagine non valida non blocca l'iscrizione: semplicemente si scarta
  imageUrl: z.unknown().optional().transform((v) => safeImageUrl(v)),
  subtitle: z
    .string()
    .trim()
    .max(80, "Il sottotitolo è troppo lungo (massimo 80 caratteri)")
    .nullish()
    .transform((v) => v || null),
  kind: z.enum(FOLLOW_KINDS as readonly [FollowKind, ...FollowKind[]]).catch("other"),
});
export const followInputParser = followInputSchema;

export const onboardingPayloadSchema = z.object({
  firstName: personName("Nome"),
  lastName: personName("Cognome"),
  birthDate: birthDateSchema,
  interests: interestsSchema,
  homeLat: z.number().min(-90).max(90),
  homeLng: z.number().min(-180).max(180),
  homeLabel: z.string().trim().min(1, "Scegli una posizione").max(80),
  radiusKm: z.number().int().min(5).max(500),
  follows: z
    .array(followInputSchema)
    .max(30, "Puoi seguire al massimo 30 nomi")
    .transform((list) => {
      const seen = new Set<string>();
      return list.filter((f) => {
        const k = `${f.category}:${f.name.toLowerCase()}`;
        if (seen.has(k)) return false;
        seen.add(k);
        return true;
      });
    }),
}) satisfies z.ZodType<OnboardingPayload, unknown>;

export const identitySchema = z.object({
  firstName: personName("Nome"),
  lastName: personName("Cognome"),
  birthDate: birthDateSchema,
});
export type IdentityInput = z.input<typeof identitySchema>;

const dateKey = z.string().regex(/^\d{4}-\d{2}-\d{2}$/, "Data non valida");
const hm = z.string().regex(/^([01]\d|2[0-3]):[0-5]\d$/, "Ora non valida");

/** Blu, Terracotta, Verde, Rosa, Ocra: leggibili sul fondo Quarzo (i vecchi pastelli si mappano in calendar/colors.ts). */
export const EVENT_COLORS = ["#3D6FA6", "#B85C38", "#4C8055", "#C2566E", "#A0711A"] as const;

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
