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
    <div className="flex flex-col md:grid md:grid-cols-7 md:rounded-3xl md:border md:border-line md:bg-white/40">
      {days.map((k) => {
        const today = k === todayKey;
        return (
          <section key={k} aria-label={longDayLabel(k)} className="flex gap-3 border-b border-line py-3 last:border-b-0 md:flex-col md:gap-2 md:border-b-0 md:border-r md:p-3 md:last:border-r-0">
            <button
              type="button"
              onClick={() => onNewEvent(k)}
              aria-label={`Nuovo evento: ${longDayLabel(k)}`}
              className="press q-focus flex min-h-11 w-14 shrink-0 flex-col items-center rounded-xl md:w-full md:flex-row md:items-center md:gap-2"
            >
              <span className="t-caption capitalize">{shortWeekday(k)}</span>
              <span className={`font-display flex size-9 items-center justify-center rounded-full text-[22px] font-semibold tabular-nums ${today ? "bg-ink text-quartz-50" : ""}`}>{dayOfMonth(k)}</span>
            </button>
            <div className="min-w-0 flex-1 md:flex-none">
              <DayContent events={events[k] ?? []} suggestions={suggestions[k] ?? []} loading={loading} onEvent={onEvent} onSuggestion={onSuggestion} />
            </div>
          </section>
        );
      })}
    </div>
  );
}
