"use client";
import { motion, type PanInfo } from "framer-motion";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState, useTransition } from "react";
import { useToast } from "@/components/ui/Toast";
import { ChevronLeftIcon, ChevronRightIcon, GearIcon, OrbitMark, PlusIcon } from "@/components/ui/quartz/Icons";
import { QButton } from "@/components/ui/quartz/QButton";
import { useIsDesktop } from "@/components/ui/useMedia";
import { acceptSuggestion, dismissSuggestion, resumeSuggestions } from "@/lib/actions/suggestions";
import type { PersonalEvent } from "@/lib/data/types";
import { addDaysKey, addMonthsKey, monthGridRange, monthKeyOf, monthTitle, weekRangeTitle, weekStartKey } from "@/lib/dates";
import type { SuggestionsResponse } from "@/lib/events/types";
import type { Suggestion } from "@/lib/ranking";
import { EventSheet, type EventDraft } from "./EventSheet";
import { eventsByDay, type View } from "./helpers";
import { MonthView } from "./MonthView";
import { SuggestionSheet } from "./SuggestionSheet";
import { WeekView } from "./WeekView";

interface Props {
  events: PersonalEvent[];
  anchor: string;
  view: View;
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

export function CalendarView({ events, anchor, view, todayKey }: Props) {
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

  // giorno selezionato (vista mese): riparte dall'anchor quando cambiano anchor o vista
  const selKey = `${anchor}|${view}`;
  const [pick, setPick] = useState<{ key: string; day: string } | null>(null);
  const selected = pick?.key === selKey ? pick.day : anchor;
  const selectDay = (k: string) => {
    if (monthKeyOf(k) === monthKeyOf(anchor)) setPick({ key: selKey, day: k });
    else go(k);
  };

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
  const [draft, setDraft] = useState<EventDraft | null>(null);
  const [active, setActive] = useState<Suggestion | null>(null);

  const newEvent = (date?: string) => {
    const fallback = view === "month" ? selected : todayKey >= range.from && todayKey <= range.to ? todayKey : range.from;
    setDraft({ event: null, date: date ?? fallback });
  };
  const openEvent = (e: PersonalEvent) => {
    if (e.id.startsWith("tmp:")) return;
    setDraft({ event: e, date: anchor });
  };
  const openSuggestion = (s: Suggestion) => setActive(s);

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

  const title = monthTitle(anchor).replace(/^./, (c) => c.toUpperCase());
  const warning = data?.warning ? WARNINGS[data.warning] : null;
  const paused = data?.density.level === "paused";

  return (
    <div
      role="region"
      aria-label="Calendario"
      aria-busy={loading || acting}
      data-view={view}
      onKeyDown={onKeyDown}
      className="mx-auto flex w-full max-w-6xl flex-1 flex-col gap-5 px-5 pb-32 pt-[max(1.25rem,env(safe-area-inset-top))] md:px-8"
    >
      <header className="flex flex-col gap-5">
        <div className="flex items-center justify-between gap-4">
          <div className="flex items-center gap-2 text-ink">
            <OrbitMark className="size-7" />
            <span className="font-display text-[20px] font-semibold leading-none tracking-[-0.01em]">Orbit</span>
          </div>
          <Link href="/settings" aria-label="Impostazioni" className="press q-focus flex size-11 items-center justify-center rounded-full border border-line bg-white/70 text-ink">
            <GearIcon />
          </Link>
        </div>
        <div className="flex flex-col gap-4 md:flex-row md:items-end md:justify-between">
          <div className="min-w-0">
            <h1 className="t-display" aria-live="polite">
              {title}
            </h1>
            {view === "week" && <p className="t-caption mt-1">{weekRangeTitle(weekStartKey(anchor))}</p>}
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3 md:justify-end md:gap-4">
            <div className="flex items-center gap-2">
              <button
                type="button"
                aria-label="Periodo precedente"
                onClick={() => shift(-1)}
                className="press q-focus flex size-11 items-center justify-center rounded-full border border-line bg-white/70 text-ink"
              >
                <ChevronLeftIcon className="size-5" />
              </button>
              <button type="button" onClick={() => go(todayKey)} className="press q-focus h-11 rounded-full border border-line bg-white/70 px-4 text-[15px] font-medium text-ink">
                Oggi
              </button>
              <button
                type="button"
                aria-label="Periodo successivo"
                onClick={() => shift(1)}
                className="press q-focus flex size-11 items-center justify-center rounded-full border border-line bg-white/70 text-ink"
              >
                <ChevronRightIcon className="size-5" />
              </button>
            </div>
            <div role="group" aria-label="Vista" className="flex gap-1 rounded-2xl bg-ink/[0.06] p-1">
              {(["week", "month"] as const).map((v) => (
                <button
                  key={v}
                  type="button"
                  aria-pressed={view === v}
                  onClick={() => go(anchor, v)}
                  className={`press q-focus min-h-11 rounded-xl px-3 text-sm font-semibold ${view === v ? "bg-white text-ink shadow-[0_1px_2px_rgb(29_27_25/0.12)]" : "text-ink-2"}`}
                >
                  {v === "week" ? "Settimana" : "Mese"}
                </button>
              ))}
            </div>
          </div>
        </div>
      </header>

      {paused && (
        <div role="region" aria-label="Suggerimenti in pausa" className="quartz-card flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between">
          <p className="t-body">Suggerimenti in pausa: ne hai scartati molti.</p>
          <QButton variant="secondary" onClick={resume} disabled={acting} className="h-11 shrink-0 px-5">
            Riattiva
          </QButton>
        </div>
      )}
      {warning && <p className="t-caption">{warning}</p>}
      {current?.failed && <p className="t-caption">Suggerimenti temporaneamente non disponibili</p>}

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
          <MonthView
            anchor={anchor}
            todayKey={todayKey}
            selected={selected}
            events={personalByDay}
            suggestions={suggestionsByDay}
            loading={loading}
            onSelect={selectDay}
            onNewEvent={newEvent}
            onEvent={openEvent}
            onSuggestion={openSuggestion}
          />
        )}
      </motion.div>

      <button
        type="button"
        onClick={() => newEvent()}
        aria-label="Nuovo evento"
        className="press q-focus fixed bottom-[max(1.5rem,env(safe-area-inset-bottom))] right-[max(1.25rem,env(safe-area-inset-right))] z-40 flex size-14 items-center justify-center rounded-full bg-ink text-quartz-50 shadow-[0_10px_30px_-10px_rgb(29_27_25/0.45)]"
      >
        <PlusIcon className="size-6" />
      </button>

      <EventSheet draft={draft} onClose={() => setDraft(null)} onSaved={toast} />
      <SuggestionSheet suggestion={active} busy={acting} onClose={() => setActive(null)} onAccept={accept} onDismiss={dismiss} />
    </div>
  );
}
