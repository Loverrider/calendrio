"use client";
import { AnimatePresence } from "framer-motion";
import type { PersonalEvent } from "@/lib/data/types";
import type { Suggestion } from "@/lib/ranking";
import { GhostCard, PersonalCard } from "./Cards";

export function DayContent({
  events,
  suggestions,
  loading,
  onEvent,
  onSuggestion,
  emptyLabel = "Libero",
  emptyClassName = "t-caption text-ink-3",
}: {
  events: PersonalEvent[];
  suggestions: Suggestion[];
  loading: boolean;
  onEvent: (e: PersonalEvent) => void;
  onSuggestion: (s: Suggestion) => void;
  emptyLabel?: string;
  emptyClassName?: string;
}) {
  const empty = events.length === 0 && suggestions.length === 0;
  return (
    <div className="flex flex-col gap-2">
      {events.map((e) => (
        <PersonalCard key={e.id} event={e} onOpen={() => onEvent(e)} />
      ))}
      <AnimatePresence initial={false}>
        {suggestions.map((s) => (
          <GhostCard key={`${s.source}:${s.id}`} suggestion={s} onOpen={() => onSuggestion(s)} />
        ))}
      </AnimatePresence>
      {loading && events.length === 0 && <div aria-hidden="true" className="shimmer h-14 rounded-2xl border border-dashed border-ink/15 bg-ink/[0.04]" />}
      {empty && !loading && <p className={emptyClassName}>{emptyLabel}</p>}
    </div>
  );
}
