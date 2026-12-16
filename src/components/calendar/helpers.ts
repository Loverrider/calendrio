import { addDaysKey, eachDayKey, localDateKey, romeTime } from "@/lib/dates";
import type { PersonalEvent } from "@/lib/data/types";

export type View = "week" | "month";

export function eventsByDay(events: PersonalEvent[]): Record<string, PersonalEvent[]> {
  const out: Record<string, PersonalEvent[]> = {};
  for (const e of events) {
    const from = localDateKey(e.startsAt);
    let to = localDateKey(e.endsAt);
    if (to < from) to = from;
    if (to > addDaysKey(from, 31)) to = addDaysKey(from, 31);
    for (const k of eachDayKey(from, to)) (out[k] ??= []).push(e);
  }
  for (const list of Object.values(out)) {
    list.sort((a, b) => Number(b.allDay) - Number(a.allDay) || Date.parse(a.startsAt) - Date.parse(b.startsAt));
  }
  return out;
}

export const eventTimeLabel = (e: PersonalEvent) => (e.allDay ? "Tutto il giorno" : `${romeTime(e.startsAt)} – ${romeTime(e.endsAt)}`);

export const isTicketUrl = (s: string | null): s is string => !!s && /^https?:\/\//i.test(s);
