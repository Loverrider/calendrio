"use client";
import type { PersonalEvent } from "@/lib/data/types";
import { dayOfMonth, eachDayKey, longDayLabel, monthKeyOf, monthGridRange } from "@/lib/dates";
import type { Suggestion } from "@/lib/ranking";
import { QButton } from "@/components/ui/quartz/QButton";
import { displayColor } from "./colors";
import { DayContent } from "./DayContent";

const HEAD = ["lun", "mar", "mer", "gio", "ven", "sab", "dom"];

export function MonthView({
  anchor,
  todayKey,
  selected,
  events,
  suggestions,
  loading,
  onSelect,
  onNewEvent,
  onEvent,
  onSuggestion,
}: {
  anchor: string;
  todayKey: string;
  selected: string;
  events: Record<string, PersonalEvent[]>;
  suggestions: Record<string, Suggestion[]>;
  loading: boolean;
  onSelect: (k: string) => void;
  onNewEvent: (k: string) => void;
  onEvent: (e: PersonalEvent) => void;
  onSuggestion: (s: Suggestion) => void;
}) {
  const { from, to } = monthGridRange(anchor);
  const days = eachDayKey(from, to);
  const month = monthKeyOf(anchor);
  return (
    <div className="flex flex-col gap-6 lg:grid lg:grid-cols-[minmax(0,1fr)_340px] lg:items-start lg:gap-8">
      <div>
        <div className="grid grid-cols-7 pb-1 text-center">
          {HEAD.map((h) => (
            <span key={h} className="t-caption py-1">
              {h}
            </span>
          ))}
        </div>
        <div className="grid grid-cols-7 md:gap-px md:overflow-hidden md:rounded-2xl md:border md:border-line md:bg-line">
          {days.map((k) => {
            const ev = events[k] ?? [];
            const sg = suggestions[k] ?? [];
            const today = k === todayKey;
            const isSelected = k === selected;
            const inMonth = monthKeyOf(k) === month;
            const label = `${longDayLabel(k)}${ev.length ? `, ${ev.length} ${ev.length === 1 ? "evento" : "eventi"}` : ""}${sg.length ? `, ${sg.length} ${sg.length === 1 ? "suggerimento" : "suggerimenti"}` : ""}`;
            return (
              <button
                key={k}
                type="button"
                onClick={() => onSelect(k)}
                aria-label={label}
                aria-pressed={isSelected}
                aria-current={today ? "date" : undefined}
                className={`press q-focus flex min-h-12 flex-col items-center gap-0.5 rounded-xl py-1 md:min-h-28 md:items-stretch md:gap-1 md:rounded-none md:p-2 ${isSelected ? "md:bg-white" : "q-hover-line md:bg-quartz-50/70"} ${inMonth ? "" : "max-md:opacity-40 md:*:opacity-40"}`}
              >
                <span
                  className={`flex size-9 items-center justify-center rounded-full text-base tabular-nums md:size-8 md:self-start md:text-sm ${
                    today ? "bg-ink font-semibold text-quartz-50" : isSelected ? "bg-white font-semibold shadow-[0_1px_3px_rgb(29_27_25/0.18)] md:shadow-none" : ""
                  }`}
                >
                  {dayOfMonth(k)}
                </span>
                {(ev.length > 0 || sg.length > 0) && (
                  <span className="flex h-1.5 items-center gap-1 md:hidden" aria-hidden="true">
                    {ev.slice(0, 3).map((e) => (
                      <span key={e.id} className="size-1.5 rounded-full" style={{ background: displayColor(e.color) }} />
                    ))}
                    {sg.length > 0 && <span className="size-1.5 rounded-full border-[1.5px] border-ink-3" />}
                  </span>
                )}
                <span className="hidden min-w-0 flex-col gap-1 md:flex" aria-hidden="true">
                  {ev.slice(0, 2).map((e) => {
                    const c = displayColor(e.color);
                    return (
                      <span
                        key={e.id}
                        className="truncate rounded-md border-l-[3px] px-1.5 py-0.5 text-left text-xs text-ink"
                        style={{ background: `color-mix(in srgb, ${c} 12%, transparent)`, borderLeftColor: c }}
                      >
                        {e.title}
                      </span>
                    );
                  })}
                  {ev.length > 2 && <span className="px-1.5 text-left text-xs text-ink-2">+{ev.length - 2}</span>}
                  {sg.length > 0 && <span className="truncate rounded-md border border-dashed border-ink/25 px-1.5 py-0.5 text-left text-xs text-ink-2">Per te</span>}
                </span>
              </button>
            );
          })}
        </div>
      </div>

      <section aria-label={`Agenda: ${longDayLabel(selected)}`} className="flex flex-col gap-4 lg:sticky lg:top-6">
        <h2 className="t-title first-letter:uppercase">{longDayLabel(selected)}</h2>
        <DayContent
          events={events[selected] ?? []}
          suggestions={suggestions[selected] ?? []}
          loading={loading}
          onEvent={onEvent}
          onSuggestion={onSuggestion}
          emptyLabel="Niente in programma"
          emptyClassName="t-body text-ink-3"
        />
        <QButton variant="secondary" onClick={() => onNewEvent(selected)} className="w-full">
          Aggiungi evento
        </QButton>
      </section>
    </div>
  );
}
