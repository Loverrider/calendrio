"use client";
import type { PersonalEvent } from "@/lib/data/types";
import { dayOfMonth, eachDayKey, longDayLabel, monthKeyOf, monthGridRange } from "@/lib/dates";
import type { Suggestion } from "@/lib/ranking";

const HEAD = ["Lun", "Mar", "Mer", "Gio", "Ven", "Sab", "Dom"];

export function MonthView({
  anchor,
  todayKey,
  events,
  suggestions,
  onOpenDay,
}: {
  anchor: string;
  todayKey: string;
  events: Record<string, PersonalEvent[]>;
  suggestions: Record<string, Suggestion[]>;
  onOpenDay: (k: string) => void;
}) {
  const { from, to } = monthGridRange(anchor);
  const days = eachDayKey(from, to);
  const month = monthKeyOf(anchor);
  return (
    <div className="glass p-2 sm:p-4">
      <div className="grid grid-cols-7 pb-2 text-center">
        {HEAD.map((h) => (
          <span key={h} className="label-caps !text-[10px]">
            {h}
          </span>
        ))}
      </div>
      <div className="grid grid-cols-7 gap-px overflow-hidden rounded-2xl bg-white/[0.06]">
        {days.map((k) => {
          const ev = events[k] ?? [];
          const sg = suggestions[k] ?? [];
          const today = k === todayKey;
          const inMonth = monthKeyOf(k) === month;
          const label = `${longDayLabel(k)}${ev.length ? `, ${ev.length} ${ev.length === 1 ? "evento" : "eventi"}` : ""}${sg.length ? `, ${sg.length} ${sg.length === 1 ? "suggerimento" : "suggerimenti"}` : ""}`;
          return (
            <button
              key={k}
              type="button"
              onClick={() => onOpenDay(k)}
              aria-label={label}
              className={`focus-ring flex min-h-[4.5rem] flex-col items-stretch gap-1 bg-[#07080d] p-1.5 text-left transition hover:bg-white/[0.06] sm:min-h-28 sm:p-2 ${inMonth ? "" : "opacity-40"}`}
            >
              <span className="flex items-center justify-between">
                <span className={`flex size-6 items-center justify-center rounded-full text-xs ${today ? "bg-accent font-medium text-[#05060a]" : "text-white/75"}`}>{dayOfMonth(k)}</span>
                {sg.length > 0 && <span className="size-1.5 rounded-full bg-accent shadow-[0_0_8px_#a8d8ff]" aria-hidden="true" />}
              </span>
              {ev.slice(0, 2).map((e) => (
                <span key={e.id} className="hidden truncate rounded-md px-1.5 py-0.5 text-[10px] sm:block" style={{ background: `${e.color ?? "#a8d8ff"}33`, color: e.color ?? "#a8d8ff" }} aria-hidden="true">
                  {e.title}
                </span>
              ))}
              {ev.length > 0 && (
                <span className="flex gap-0.5 sm:hidden" aria-hidden="true">
                  {ev.slice(0, 3).map((e) => (
                    <span key={e.id} className="h-1 flex-1 rounded-full" style={{ background: e.color ?? "#a8d8ff" }} />
                  ))}
                </span>
              )}
              {ev.length > 2 && (
                <span className="hidden text-[10px] text-white/50 sm:block" aria-hidden="true">
                  +{ev.length - 2}
                </span>
              )}
            </button>
          );
        })}
      </div>
    </div>
  );
}
