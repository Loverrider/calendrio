"use client";
import type { PersonalEvent } from "@/lib/data/types";
import { dayOfMonth, eachDayKey, addDaysKey, longDayLabel, shortWeekday } from "@/lib/dates";
import type { Suggestion } from "@/lib/ranking";
import { DayContent } from "./DayContent";

export function WeekView({
  weekStart,
  todayKey,
  events,
  suggestions,
  loading,
  onNewEvent,
  onEvent,
  onSuggestion,
}: {
  weekStart: string;
  todayKey: string;
  events: Record<string, PersonalEvent[]>;
  suggestions: Record<string, Suggestion[]>;
  loading: boolean;
  onNewEvent: (dateKey: string) => void;
  onEvent: (e: PersonalEvent) => void;
  onSuggestion: (s: Suggestion) => void;
}) {
  const days = eachDayKey(weekStart, addDaysKey(weekStart, 6));
  return (
    <div className="grid grid-cols-1 gap-3 md:grid-cols-7 md:gap-2">
      {days.map((k) => {
        const today = k === todayKey;
        return (
          <section key={k} aria-label={longDayLabel(k)} className={`glass flex flex-col gap-3 p-4 md:rounded-2xl md:p-3 ${today ? "border-accent/40" : ""}`}>
            <button
              type="button"
              onClick={() => onNewEvent(k)}
              aria-label={`Nuovo evento: ${longDayLabel(k)}`}
              className="focus-ring flex min-h-11 items-baseline gap-2 rounded-xl text-left md:flex-col md:gap-0"
            >
              <span className={`label-caps ${today ? "!text-accent" : ""}`}>{shortWeekday(k)}</span>
              <span className={`text-2xl font-light ${today ? "text-accent" : ""}`}>{dayOfMonth(k)}</span>
              {today && <span className="ml-auto text-[10px] uppercase tracking-[0.2em] text-accent md:ml-0">Oggi</span>}
            </button>
            <DayContent events={events[k] ?? []} suggestions={suggestions[k] ?? []} loading={loading} onEvent={onEvent} onSuggestion={onSuggestion} />
          </section>
        );
      })}
    </div>
  );
}
