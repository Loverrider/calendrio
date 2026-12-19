"use client";
import { motion, useReducedMotion } from "framer-motion";
import type { PersonalEvent } from "@/lib/data/types";
import { romeTime } from "@/lib/dates";
import type { Suggestion } from "@/lib/ranking";
import { displayColor } from "./colors";
import { eventTimeLabel } from "./helpers";

export function PersonalCard({ event, onOpen }: { event: PersonalEvent; onOpen: () => void }) {
  return (
    <button
      type="button"
      onClick={onOpen}
      className="press q-focus q-hover-line flex min-h-11 w-full gap-3 rounded-2xl border border-line bg-white/80 px-3.5 py-3 text-left"
    >
      <span className="w-1 shrink-0 self-stretch rounded-full" style={{ background: displayColor(event.color) }} aria-hidden="true" />
      <span className="min-w-0 flex-1">
        <span className="t-caption flex flex-wrap items-center gap-x-2 gap-y-1 tabular-nums">
          {eventTimeLabel(event)}
          {event.source && <span className="rounded-full bg-rose-quartz/60 px-2 text-xs font-medium text-ink">da Orbit</span>}
        </span>
        <span className="block truncate text-base font-semibold">{event.title}</span>
        {event.location && <span className="t-caption block truncate text-ink-3">{event.location}</span>}
      </span>
    </button>
  );
}

export function GhostCard({ suggestion: s, onOpen }: { suggestion: Suggestion; onOpen: () => void }) {
  const reduce = useReducedMotion();
  const time = s.allDay ? "Tutto il giorno" : romeTime(s.startsAt);
  const venue = [s.venueName, s.city].filter(Boolean).join(", ");
  return (
    <motion.button
      type="button"
      layout={!reduce}
      initial={reduce ? false : { opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      exit={reduce ? { opacity: 0 } : { opacity: 0, scale: 0.96 }}
      transition={{ duration: reduce ? 0.01 : 0.24, ease: [0.23, 1, 0.32, 1] }}
      onClick={onOpen}
      aria-label={`Suggerimento per te: ${s.title}, ${time}`}
      className="press q-focus q-hover-line flex min-h-11 w-full flex-col gap-1 rounded-2xl border border-dashed border-ink/20 bg-quartz-50/60 px-3.5 py-3 text-left"
    >
      <span className="flex items-center justify-between gap-2">
        <span className="rounded-full bg-rose-quartz/70 px-2 text-xs font-medium text-ink">Per te</span>
        <span className="t-caption tabular-nums">{time}</span>
      </span>
      <span className="block truncate text-base font-semibold">{s.title}</span>
      {venue && <span className="t-caption block truncate text-ink-3">{venue}</span>}
      <span className="t-caption">{s.reason}</span>
    </motion.button>
  );
}
