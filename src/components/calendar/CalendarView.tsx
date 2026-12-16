"use client";
import { motion, type PanInfo } from "framer-motion";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState, useTransition } from "react";
import { Button } from "@/components/ui/Button";
import { useToast } from "@/components/ui/Toast";
import { useIsDesktop } from "@/components/ui/useMedia";
import { acceptSuggestion, dismissSuggestion, resumeSuggestions } from "@/lib/actions/suggestions";
import type { PersonalEvent } from "@/lib/data/types";
import { addDaysKey, addMonthsKey, monthGridRange, monthKeyOf, monthTitle, weekRangeTitle, weekStartKey } from "@/lib/dates";
import type { SuggestionsResponse } from "@/lib/events/types";
import type { Suggestion } from "@/lib/ranking";
import { DaySheet } from "./DaySheet";
import { EventSheet, type EventDraft } from "./EventSheet";
import { eventsByDay, type View } from "./helpers";
import { MonthView } from "./MonthView";
import { SuggestionSheet } from "./SuggestionSheet";
import { WeekView } from "./WeekView";

interface Props {
  events: PersonalEvent[];
  anchor: string;
  view: View;
  viewExplicit: boolean;
  todayKey: string;
}

interface Fetched {
  range: string;
  nonce: number;
  data: SuggestionsResponse | null;
  failed: boolean;
}

const WARNINGS: Record<string, string> = {
  missing_api_key: "Suggerimenti non disponibili: chiave Ticketmaster mancante",
  rate_limited: "Suggerimenti temporaneamente non disponibili",
  provider_error: "Suggerimenti temporaneamente non disponibili",
};

export function CalendarView({ events, anchor, view, viewExplicit, todayKey }: Props) {
  const router = useRouter();
  const toast = useToast();
  const desktop = useIsDesktop();
  const [navPending, startNav] = useTransition();

  const range = useMemo(() => (view === "week" ? { from: weekStartKey(anchor), to: addDaysKey(weekStartKey(anchor), 6) } : monthGridRange(anchor)), [view, anchor]);
  const rangeKey = `${range.from}|${range.to}`;

  const go = useCallback(
    (d: string, v: View = view, replace = false) => {
      startNav(() => {
        const url = `/?d=${d}&v=${v}`;
        if (replace) router.replace(url);
        else router.push(url);
      });
    },
    [router, view],
  );

  // viewport grande senza ?v: vista mese (lato client, per evitare mismatch di idratazione)
  useEffect(() => {
    if (!viewExplicit && desktop && view === "week") go(anchor, "month", true);
  }, [viewExplicit, desktop, view, anchor, go]);

  // ---- suggerimenti (client-side) ----
  const [nonce, setNonce] = useState(0);
  const [fetched, setFetched] = useState<Fetched | null>(null);
  useEffect(() => {
    const ac = new AbortController();
    fetch(`/api/suggestions?from=${range.from}&to=${range.to}`, { signal: ac.signal, cache: "no-store" })
      .then(async (r) => {
        if (r.status === 409) {
          router.replace("/onboarding");
          return;
        }
        if (!r.ok) throw new Error(String(r.status));
        const data = (await r.json()) as SuggestionsResponse;
        setFetched({ range: rangeKey, nonce, data, failed: false });
      })
      .catch((e) => {
        if (e?.name !== "AbortError") setFetched({ range: rangeKey, nonce, data: null, failed: true });
      });
    return () => ac.abort();
  }, [range.from, range.to, rangeKey, nonce, router]);

  const current = fetched?.range === rangeKey ? fetched : null;
  const loading = !fetched || fetched.range !== rangeKey || fetched.nonce !== nonce;
  const data = current?.data ?? null;

  // ---- stato ottimistico ----
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const [optimistic, setOptimistic] = useState<{ base: PersonalEvent[]; list: PersonalEvent[] }>({ base: events, list: [] });
  const [acting, setActing] = useState(false);

  const personal = useMemo(() => {
    const extra = optimistic.base === events ? optimistic.list : [];
    const have = new Set(events.map((e) => `${e.source}|${e.sourceExternalId}`));
    return [...events, ...extra.filter((e) => !have.has(`${e.source}|${e.sourceExternalId}`))];
  }, [events, optimistic]);
  const personalByDay = useMemo(() => eventsByDay(personal), [personal]);
  const suggestionsByDay = useMemo(() => {
    const out: Record<string, Suggestion[]> = {};
    for (const [k, list] of Object.entries(data?.days ?? {})) out[k] = list.filter((s) => !hidden.has(`${s.source}:${s.id}`));
    return out;
  }, [data, hidden]);

  // ---- sheet ----
  const [dayKey, setDayKey] = useState<string | null>(null);
  const [draft, setDraft] = useState<EventDraft | null>(null);
  const [active, setActive] = useState<Suggestion | null>(null);

  const newEvent = (date?: string) => {
    setDayKey(null);
    setDraft({ event: null, date: date ?? (todayKey >= range.from && todayKey <= range.to ? todayKey : range.from) });
  };
  const openEvent = (e: PersonalEvent) => {
    if (e.id.startsWith("tmp:")) return;
    setDayKey(null);
    setDraft({ event: e, date: anchor });
  };
  const openSuggestion = (s: Suggestion) => {
    setDayKey(null);
    setActive(s);
  };

  const accept = async (s: Suggestion) => {
    setActing(true);
    setActive(null);
    const key = `${s.source}:${s.id}`;
    setHidden((h) => new Set(h).add(key));
    const tmp: PersonalEvent = {
      id: `tmp:${key}`,
      title: s.title,
      notes: s.url,
      startsAt: s.startsAt,
      endsAt: s.startsAt,
      allDay: s.allDay,
      location: [s.venueName, s.city].filter(Boolean).join(", ") || null,
      color: null,
      source: s.source,
      sourceExternalId: s.id,
    };
    setOptimistic((o) => ({ base: events, list: [...(o.base === events ? o.list : []), tmp] }));
    try {
      await acceptSuggestion({
        id: s.id,
        source: s.source,
        title: s.title,
        startsAt: s.startsAt,
        allDay: s.allDay,
        venueName: s.venueName,
        city: s.city,
        url: s.url,
        primaryTopic: s.primaryTopic,
      });
      toast("Aggiunto");
    } catch {
      setHidden((h) => {
        const n = new Set(h);
        n.delete(key);
        return n;
      });
      setOptimistic((o) => ({ ...o, list: o.list.filter((e) => e.id !== tmp.id) }));
      toast("Impossibile aggiungere l'evento");
    }
    setNonce((n) => n + 1);
    setActing(false);
  };

  const dismiss = async (s: Suggestion) => {
    setActing(true);
    setActive(null);
    const key = `${s.source}:${s.id}`;
    setHidden((h) => new Set(h).add(key));
    try {
      await dismissSuggestion({ id: s.id, source: s.source, primaryTopic: s.primaryTopic });
      toast("Suggerimento nascosto");
    } catch {
      setHidden((h) => {
        const n = new Set(h);
        n.delete(key);
        return n;
      });
      toast("Operazione non riuscita");
    }
    setNonce((n) => n + 1);
    setActing(false);
  };

  const resume = async () => {
    setActing(true);
    try {
      await resumeSuggestions();
      setHidden(new Set());
      toast("Suggerimenti riattivati");
    } catch {
      toast("Operazione non riuscita");
    }
    setNonce((n) => n + 1);
    setActing(false);
  };

  // ---- navigazione ----
  const shift = (dir: 1 | -1) => {
    if (view === "week") return go(addDaysKey(anchor, 7 * dir));
    const next = addMonthsKey(anchor, dir);
    go(monthKeyOf(next) === monthKeyOf(todayKey) ? todayKey : next);
  };
  const onDragEnd = (_: unknown, info: PanInfo) => {
    if (info.offset.x < -80 || info.velocity.x < -600) shift(1);
    else if (info.offset.x > 80 || info.velocity.x > 600) shift(-1);
  };
  const onKeyDown = (e: React.KeyboardEvent) => {
    const t = e.target as HTMLElement;
    if (["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName) || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === "ArrowLeft") shift(-1);
    else if (e.key === "ArrowRight") shift(1);
  };

  const title = monthTitle(anchor);
  const warning = data?.warning ? WARNINGS[data.warning] : null;
  const paused = data?.density.level === "paused";

  return (
    <div
      role="region"
      aria-label="Calendario"
      aria-busy={loading || acting}
      data-view={view}
      onKeyDown={onKeyDown}
      className="mx-auto flex w-full max-w-6xl flex-1 flex-col gap-5 px-4 pb-32 pt-[max(1.5rem,env(safe-area-inset-top))] md:px-8"
    >
      <header className="flex flex-col gap-4">
        <div className="flex items-start justify-between gap-4">
          <div>
            <p className="label-caps">Orbit</p>
            <h1 className="mt-1 text-4xl font-light tracking-tight md:text-5xl" aria-live="polite">
              {title}
            </h1>
            {view === "week" && <p className="mt-1 text-sm text-white/55">{weekRangeTitle(weekStartKey(anchor))}</p>}
          </div>
          <Link href="/settings" aria-label="Impostazioni" className="focus-ring flex size-11 items-center justify-center rounded-full border border-white/10 bg-white/[0.04] text-white/70 hover:bg-white/10">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <circle cx="12" cy="12" r="3" />
              <path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z" />
            </svg>
          </Link>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Button aria-label="Periodo precedente" onClick={() => shift(-1)} className="!px-0 size-11">
              ‹
            </Button>
            <Button onClick={() => go(todayKey)}>Oggi</Button>
            <Button aria-label="Periodo successivo" onClick={() => shift(1)} className="!px-0 size-11">
              ›
            </Button>
          </div>
          <div role="group" aria-label="Vista" className="flex rounded-full border border-white/10 bg-white/[0.04] p-1">
            {(["week", "month"] as const).map((v) => (
              <button
                key={v}
                type="button"
                aria-pressed={view === v}
                onClick={() => go(anchor, v)}
                className={`focus-ring min-h-11 rounded-full px-4 text-sm transition ${view === v ? "bg-white/15 text-ink" : "text-white/55 hover:text-ink"}`}
              >
                {v === "week" ? "Settimana" : "Mese"}
              </button>
            ))}
          </div>
        </div>
      </header>

      {paused && (
        <div role="region" aria-label="Suggerimenti in pausa" className="glass flex flex-col gap-3 px-5 py-4 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-sm text-white/80">Suggerimenti in pausa — ne hai scartati molti. Li riattivo?</p>
          <Button variant="primary" onClick={resume} disabled={acting}>
            Riattiva
          </Button>
        </div>
      )}
      {warning && <p className="text-xs text-white/45">{warning}</p>}
      {current?.failed && <p className="text-xs text-white/45">Suggerimenti temporaneamente non disponibili</p>}

      <motion.div
        drag={desktop ? false : "x"}
        dragSnapToOrigin
        dragElastic={0.15}
        onDragEnd={onDragEnd}
        className={`transition-opacity ${navPending ? "opacity-60" : ""}`}
      >
        {view === "week" ? (
          <WeekView
            weekStart={weekStartKey(anchor)}
            todayKey={todayKey}
            events={personalByDay}
            suggestions={suggestionsByDay}
            loading={loading}
            onNewEvent={newEvent}
            onEvent={openEvent}
            onSuggestion={openSuggestion}
          />
        ) : (
          <MonthView anchor={anchor} todayKey={todayKey} events={personalByDay} suggestions={suggestionsByDay} onOpenDay={setDayKey} />
        )}
      </motion.div>

      <button
        type="button"
        onClick={() => newEvent()}
        aria-label="Nuovo evento"
        className="focus-ring fixed bottom-[max(1.5rem,env(safe-area-inset-bottom))] right-[max(1.5rem,env(safe-area-inset-right))] z-40 flex size-14 items-center justify-center rounded-full bg-accent text-3xl font-light text-[#05060a] shadow-[0_8px_40px_-8px_rgba(168,216,255,0.6)] transition hover:brightness-110"
      >
        <span aria-hidden="true">+</span>
      </button>

      <DaySheet
        dateKey={dayKey}
        events={dayKey ? (personalByDay[dayKey] ?? []) : []}
        suggestions={dayKey ? (suggestionsByDay[dayKey] ?? []) : []}
        loading={loading}
        onClose={() => setDayKey(null)}
        onNewEvent={newEvent}
        onEvent={openEvent}
        onSuggestion={openSuggestion}
      />
      <EventSheet draft={draft} onClose={() => setDraft(null)} onSaved={toast} />
      <SuggestionSheet suggestion={active} busy={acting} onClose={() => setActive(null)} onAccept={accept} onDismiss={dismiss} />
    </div>
  );
}
