"use client";
import { AnimatePresence } from "framer-motion";
import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { Avatar } from "@/components/ui/quartz/Avatar";
import { PlusIcon } from "@/components/ui/quartz/Icons";
import { QButton } from "@/components/ui/quartz/QButton";
import { searchAttractions } from "@/lib/actions/follows";
import {
  defaultKindFor,
  type AttractionHit,
  type FollowCategory,
  type FollowInput,
} from "@/lib/contracts";
import { FollowCard } from "./FollowCard";
import { MAX_FOLLOWS } from "./model";

interface FollowPickerProps {
  category: FollowCategory;
  title: string;
  /** Seguiti di questa categoria. */
  follows: FollowInput[];
  /** Seguiti in totale, tutte le categorie (tetto 30). */
  totalCount: number;
  onAdd: (input: FollowInput) => void;
  onRemove: (name: string) => void;
}

const MAX_HITS = 8;
const DEBOUNCE_MS = 300;
const PHOTO_SOURCES: Partial<Record<AttractionHit["source"], string>> = {
  deezer: "Deezer",
  thesportsdb: "TheSportsDB",
  wikipedia: "Wikipedia",
};

/** "A", "A e B", "A, B e C". */
const joinNames = (names: string[]) =>
  names.length > 1
    ? `${names.slice(0, -1).join(", ")} e ${names[names.length - 1]}`
    : (names[0] ?? "");

/** Campo con suggerimenti (combobox ARIA). Invio sul testo libero lo aggiunge così com'è. */
export function FollowPicker({
  category,
  title,
  follows,
  totalCount,
  onAdd,
  onRemove,
}: FollowPickerProps) {
  const uid = useId();
  const inputId = `${uid}-input`;
  const listId = `${uid}-list`;
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<AttractionHit[]>([]);
  /** Ricerca a cui si riferiscono `hits`: finché è diversa dal testo scritto, si sta cercando. */
  const [settledFor, setSettledFor] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const [note, setNote] = useState<string | null>(null);
  const latest = useRef(0);

  const q = query.trim();
  const followed = new Set(follows.map((f) => f.name.toLowerCase()));
  const options =
    q.length >= 2
      ? hits
          .filter((h) => !followed.has(h.name.toLowerCase()))
          .slice(0, MAX_HITS)
      : [];
  const loading = q.length >= 2 && settledFor !== q;
  const exact = options.find((h) => h.name.toLowerCase() === q.toLowerCase());
  // ultima riga: aggiungere il testo così com'è, se nessun suggerimento coincide
  const showManual = q.length >= 2 && !exact && !followed.has(q.toLowerCase());
  const rowCount = options.length + (showManual ? 1 : 0);
  const listOpen = open && rowCount > 0 && (options.length > 0 || !loading);
  const sources = joinNames(
    [
      ...new Set(
        options.filter((h) => h.imageUrl).map((h) => PHOTO_SOURCES[h.source]),
      ),
    ].filter((x): x is string => !!x),
  );

  // Ricerca con debounce; le risposte arrivate in ritardo (richiesta superata) vengono ignorate.
  useEffect(() => {
    const id = ++latest.current;
    if (q.length < 2) return;
    const t = setTimeout(async () => {
      try {
        const res = await searchAttractions(q, category);
        if (id !== latest.current) return;
        setHits(res);
        setSettledFor(q);
        setActive(-1);
      } catch {
        if (id !== latest.current) return;
        setHits([]);
        setSettledFor(q);
      }
    }, DEBOUNCE_MS);
    return () => clearTimeout(t);
  }, [q, category]);

  const reset = () => {
    latest.current++;
    setQuery("");
    setHits([]);
    setSettledFor("");
    setOpen(false);
    setActive(-1);
  };

  const addHit = (h: AttractionHit) =>
    add({
      name: h.name,
      externalId: h.id,
      imageUrl: h.imageUrl,
      subtitle: h.subtitle,
      kind: h.kind,
    });
  const addManual = (rawName: string) =>
    add({
      name: rawName,
      externalId: null,
      imageUrl: null,
      subtitle: null,
      kind: defaultKindFor(category),
    });

  const add = (input: Omit<FollowInput, "category">) => {
    const name = input.name.trim().slice(0, 80);
    if (!name) return;
    if (followed.has(name.toLowerCase())) {
      setNote("Lo segui già.");
      reset();
      return;
    }
    if (totalCount >= MAX_FOLLOWS) {
      setNote(`Puoi seguire al massimo ${MAX_FOLLOWS} nomi.`);
      return;
    }
    setNote(null);
    onAdd({ ...input, category, name });
    reset();
  };

  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      if (rowCount === 0) return;
      e.preventDefault();
      setOpen(true);
      const step = e.key === "ArrowDown" ? 1 : -1;
      setActive((a) => (a + step + rowCount) % rowCount);
    } else if (e.key === "Enter") {
      e.preventDefault();
      const hit = listOpen && active >= 0 ? options[active] : (exact ?? null);
      if (hit) addHit(hit);
      else addManual(query);
    } else if (e.key === "Escape" && listOpen) {
      e.preventDefault();
      e.stopPropagation();
      setOpen(false);
      setActive(-1);
    }
  };

  return (
    // altezza minima: la pagina può scorrere abbastanza da tenere il campo in alto e l'elenco sopra la barra del pulsante
    <div className="flex min-h-[36rem] flex-col gap-4">
      <div className="flex flex-col gap-1">
        <h2 className="t-title">
          <label htmlFor={inputId}>{title}</label>
        </h2>
        <p className="t-caption">Ti avvisiamo quando sono vicino a te.</p>
      </div>

      <div className="relative flex items-start gap-2">
        <div className="relative min-w-0 flex-1 scroll-mt-24">
          <input
            id={inputId}
            role="combobox"
            aria-expanded={listOpen}
            aria-controls={listId}
            aria-autocomplete="list"
            aria-activedescendant={
              listOpen && active >= 0 ? `${uid}-opt-${active}` : undefined
            }
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setOpen(true);
              setActive(-1);
              setNote(null);
            }}
            onFocus={(e) => {
              setOpen(true);
              // porta il campo in alto: i suggerimenti restano sopra la barra del pulsante
              e.currentTarget.parentElement?.scrollIntoView({ block: "start" });
            }}
            onBlur={() => setOpen(false)}
            onKeyDown={onKeyDown}
            type="text"
            autoComplete="off"
            autoCapitalize="words"
            autoCorrect="off"
            spellCheck={false}
            enterKeyHint="done"
            maxLength={80}
            placeholder="Scrivi un nome"
            className="q-input"
            style={{ paddingRight: 84 }}
          />
          <span
            aria-live="polite"
            className="pointer-events-none absolute top-1/2 right-4 -translate-y-1/2 text-[13px] text-ink-3"
          >
            {loading ? "Cerco…" : ""}
          </span>
        </div>
        {q && (
          <QButton
            variant="secondary"
            onClick={() => addManual(query)}
            className="shrink-0 px-4"
          >
            Aggiungi
          </QButton>
        )}
        {/* a tutta la riga (campo + pulsante), subito sotto il campo */}
        <div
          hidden={!listOpen}
          className="absolute inset-x-0 top-[calc(100%+6px)] z-20overflow-hidden rounded-2xl bg-white shadow-[0_0_0_1px_rgb(29_27_25/0.08),0_16px_40px_-12px_rgb(29_27_25/0.25)]"
        >
          <ul
            id={listId}
            role="listbox"
            aria-label="Suggerimenti"
            className="max-h-[min(50dvh,352px)] overflow-y-auto overscroll-contain p-1"
          >
            {options.map((h, i) => (
              <li
                key={`${h.source}:${h.id ?? h.name}`}
                id={`${uid}-opt-${i}`}
                role="option"
                aria-selected={i === active}
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => addHit(h)}
                className={`flex min-h-16 cursor-pointer items-center gap-3 rounded-xl px-2 ${i === active ? "bg-ink/[0.07]" : ""}`}
              >
                <Avatar
                  name={h.name}
                  imageUrl={h.imageUrl}
                  kind={h.kind}
                  size={44}
                />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-base leading-5 font-semibold text-ink">
                    {h.name}
                  </span>
                  {h.subtitle && (
                    <span className="block truncate text-[13px] leading-[18px] text-ink-2">
                      {h.subtitle}
                    </span>
                  )}
                </span>
              </li>
            ))}
            {showManual && (
              <li
                id={`${uid}-opt-${options.length}`}
                role="option"
                aria-selected={active === options.length}
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => addManual(query)}
                className={`flex min-h-16 cursor-pointer items-center gap-3 rounded-xl px-2 ${active === options.length ? "bg-ink/[0.07]" : ""}`}
              >
                <span
                  aria-hidden="true"
                  className="flex size-11 shrink-0 items-center justify-center rounded-full bg-quartz-200 text-ink-2"
                >
                  <PlusIcon className="size-5" />
                </span>
                <span className="min-w-0 flex-1 truncate text-base leading-5 font-semibold text-ink">
                  Aggiungi «{q}»
                </span>
              </li>
            )}
          </ul>
          {sources && (
            <p className="px-3 pt-1 pb-2.5 text-xs text-ink-3">
              Foto da {sources}
            </p>
          )}
        </div>
      </div>
      {note && (
        <p role="status" className="t-caption -mt-2">
          {note}
        </p>
      )}

      {follows.length > 0 && (
        <ul className="flex flex-col gap-2" aria-label="Che segui">
          <AnimatePresence initial={false}>
            {follows.map((f) => (
              <FollowCard
                key={f.name.toLowerCase()}
                follow={f}
                onRemove={() => onRemove(f.name)}
              />
            ))}
          </AnimatePresence>
        </ul>
      )}
    </div>
  );
}
