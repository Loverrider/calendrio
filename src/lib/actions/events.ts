"use server";
import { revalidatePath } from "next/cache";
import { z } from "zod";
import { requireRepo } from "@/lib/auth";
import type { PersonalEvent } from "@/lib/data/types";
import { buildEventInput, type EventFormInput } from "@/lib/schemas";

export type EventResult = { ok: true; event: PersonalEvent } | { ok: false; error: string };

const id = z.string().min(1).max(200);

export async function createEvent(form: EventFormInput): Promise<EventResult> {
  const built = buildEventInput(form);
  if (!built.ok) return built;
  const repo = await requireRepo();
  const event = await repo.createEvent({ ...built.value, source: null, sourceExternalId: null });
  revalidatePath("/");
  return { ok: true, event };
}

export async function updateEvent(eventId: string, form: EventFormInput): Promise<EventResult> {
  const idParsed = id.safeParse(eventId);
  if (!idParsed.success) return { ok: false, error: "Evento non valido" };
  const built = buildEventInput(form);
  if (!built.ok) return built;
  const repo = await requireRepo();
  try {
    const event = await repo.updateEvent(idParsed.data, built.value);
    revalidatePath("/");
    return { ok: true, event };
  } catch {
    return { ok: false, error: "Evento non trovato" };
  }
}

export async function deleteEvent(eventId: string): Promise<{ ok: boolean }> {
  const idParsed = id.safeParse(eventId);
  if (!idParsed.success) return { ok: false };
  const repo = await requireRepo();
  await repo.deleteEvent(idParsed.data);
  revalidatePath("/");
  return { ok: true };
}
