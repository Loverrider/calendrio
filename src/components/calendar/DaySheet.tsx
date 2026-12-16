"use client";
import { Button } from "@/components/ui/Button";
import { Sheet } from "@/components/ui/Sheet";
import type { PersonalEvent } from "@/lib/data/types";
import { longDayLabel } from "@/lib/dates";
import type { Suggestion } from "@/lib/ranking";
import { DayContent } from "./DayContent";

export function DaySheet({
  dateKey,
  events,
  suggestions,
  loading,
  onClose,
  onNewEvent,
  onEvent,
  onSuggestion,
}: {
  dateKey: string | null;
  events: PersonalEvent[];
  suggestions: Suggestion[];
  loading: boolean;
  onClose: () => void;
  onNewEvent: (k: string) => void;
  onEvent: (e: PersonalEvent) => void;
  onSuggestion: (s: Suggestion) => void;
}) {
  return (
    <Sheet open={!!dateKey} onClose={onClose} title={dateKey ? longDayLabel(dateKey) : "Giorno"}>
      {dateKey && (
        <div className="flex flex-col gap-5">
          <DayContent events={events} suggestions={suggestions} loading={loading} onEvent={onEvent} onSuggestion={onSuggestion} />
          <Button onClick={() => onNewEvent(dateKey)}>Aggiungi evento</Button>
        </div>
      )}
    </Sheet>
  );
}
