"use client";
import { motion, useReducedMotion } from "framer-motion";
import type { PersonalEvent } from "@/lib/data/types";
import { romeTime } from "@/lib/dates";
import type { Suggestion } from "@/lib/ranking";
import { eventTimeLabel } from "./helpers";

const ACCENT = "#a8d8ff";

export function PersonalCard({ event, onOpen }: { event: PersonalEvent; onOpen: () => void }) {
  const color = event.color ?? ACCENT;
  return (
    <button
      type="button"
      onClick={onOpen}
      className="focus-ring flex w-full min-h-11 gap-3 rounded-2xl border border-white/10 bg-white/[0.07] p-3 text-left transition hover:bg-white/[0.11]"
    >
      <span className="w-1 shrink-0 self-stretch rounded-full" style={{ background: color }} aria-hidden="true" />
      <span className="min-w-0 flex-1">
        <span className="block text-xs text-white/55">
          {eventTimeLabel(event)}
          {event.source && <span className="ml-2 rounded-full border border-accent/30 px-2 py-0.5 text-[10px] text-accent">da Orbit</span>}
        </span>
        <span className="block truncate text-sm font-medium">{event.title}</span>
        {event.location && <span className="block truncate text-xs text-white/50">{event.location}</span>}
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
      exit={reduce ? { opacity: 0 } : { opacity: 0, scale: 0.94, y: -4 }}
      transition={reduce ? { duration: 0 } : { type: "spring", stiffness: 260, damping: 30 }}
      onClick={onOpen}
      aria-label={`Suggerimento per te: ${s.title}, ${time}`}
      className="focus-ring flex w-full min-h-11 flex-col gap-1 rounded-2xl border border-dashed border-white/20 bg-white/[0.02] p-3 text-left shadow-[0_0_24px_-8px_rgba(168,216,255,0.35)] transition hover:bg-white/[0.06]"
    >
      <span className="flex items-center justify-between text-[10px] uppercase tracking-[0.2em] text-accent/90">
        <span>Per te</span>
        <span className="text-white/55 normal-case tracking-normal">{time}</span>
      </span>
      <span className="truncate text-sm text-ink/90">{s.title}</span>
      {venue && <span className="truncate text-xs text-white/50">{venue}</span>}
      <span className="text-xs text-white/45">{s.reason}</span>
    </motion.button>
  );
}
