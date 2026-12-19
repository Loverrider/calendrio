"use client";
import { useState } from "react";
import { CheckIcon, ExternalLinkIcon, TicketIcon } from "@/components/ui/quartz/Icons";
import { QButton } from "@/components/ui/quartz/QButton";
import { QField } from "@/components/ui/quartz/QField";
import { QSheet } from "@/components/ui/quartz/QSheet";
import { createEvent, deleteEvent, updateEvent } from "@/lib/actions/events";
import type { PersonalEvent } from "@/lib/data/types";
import { localDateKey, romeTime } from "@/lib/dates";
import { displayColor, EVENT_PALETTE } from "./colors";
import { isTicketUrl } from "./helpers";

export interface EventDraft {
  event: PersonalEvent | null;
  date: string;
}

export function EventSheet({ draft, onClose, onSaved }: { draft: EventDraft | null; onClose: () => void; onSaved: (msg: string) => void }) {
  // Tiene l'ultima bozza per far finire l'animazione di uscita; `seq` azzera il modulo a ogni apertura.
  const [last, setLast] = useState<{ draft: EventDraft | null; seq: number }>({ draft, seq: 0 });
  if (draft && draft !== last.draft) setLast({ draft, seq: last.seq + 1 });
  const shown = draft ?? last.draft;
  if (!shown) return null;
  return <EventDialog key={last.seq} draft={shown} open={!!draft} onClose={onClose} onSaved={onSaved} />;
}

function EventDialog({ draft, open, onClose, onSaved }: { draft: EventDraft; open: boolean; onClose: () => void; onSaved: (msg: string) => void }) {
  const ev = draft.event;
  const [title, setTitle] = useState(ev?.title ?? "");
  const [allDay, setAllDay] = useState(ev?.allDay ?? false);
  const [date, setDate] = useState(ev ? localDateKey(ev.startsAt) : draft.date);
  const [start, setStart] = useState(ev && !ev.allDay ? romeTime(ev.startsAt) : "09:00");
  const [end, setEnd] = useState(ev && !ev.allDay ? romeTime(ev.endsAt) : "10:00");
  const [location, setLocation] = useState(ev?.location ?? "");
  const [notes, setNotes] = useState(ev?.notes ?? "");
  const [color, setColor] = useState(ev?.color ? displayColor(ev.color) : EVENT_PALETTE[0].value);
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const form = { title, allDay, date, startTime: start, endTime: end, location, notes, color };
    const res = ev ? await updateEvent(ev.id, form) : await createEvent(form);
    setBusy(false);
    if (!res.ok) return setError(res.error);
    onSaved(ev ? "Evento aggiornato" : "Evento creato");
    onClose();
  };

  const remove = async () => {
    if (!ev) return;
    setBusy(true);
    const res = await deleteEvent(ev.id);
    setBusy(false);
    if (!res.ok) {
      setConfirming(false);
      return setError("Impossibile eliminare l'evento");
    }
    onSaved("Evento eliminato");
    onClose();
  };

  const actions = confirming ? (
    <div className="flex flex-col gap-3">
      <p className="t-body font-medium">Eliminare questo evento?</p>
      <div className="flex gap-3">
        <QButton variant="secondary" onClick={() => setConfirming(false)} className="flex-1 px-4">
          Annulla
        </QButton>
        <button
          type="button"
          onClick={remove}
          disabled={busy}
          className="press q-focus h-[52px] flex-1 rounded-2xl bg-danger px-4 text-base font-semibold text-white disabled:cursor-default disabled:opacity-40"
        >
          Sì, elimina
        </button>
      </div>
    </div>
  ) : (
    <div className="flex gap-3">
      {ev && (
        <QButton variant="secondary" onClick={() => setConfirming(true)} disabled={busy} className="px-5 text-danger">
          Elimina
        </QButton>
      )}
      <QButton type="submit" form="event-form" disabled={busy} className="flex-1">
        Salva
      </QButton>
    </div>
  );

  const footer = (
    <div className="flex flex-col gap-3">
      {error && (
        <p role="alert" className="t-caption text-danger">
          {error}
        </p>
      )}
      {actions}
    </div>
  );

  return (
    <QSheet open={open} onClose={onClose} title={ev ? "Modifica evento" : "Nuovo evento"} footer={footer}>
      <form id="event-form" onSubmit={save} className="flex flex-col gap-5 pt-1" noValidate>
        {ev?.source && (
          <p className="t-caption flex flex-wrap items-center gap-3">
            <span className="rounded-full bg-rose-quartz/60 px-2 text-xs font-medium text-ink">da Orbit</span>
            {isTicketUrl(ev.notes) && (
              <a href={ev.notes} target="_blank" rel="noopener noreferrer" className="q-focus inline-flex min-h-11 items-center gap-1.5 font-medium text-ink underline decoration-ink/25 underline-offset-4">
                <TicketIcon className="size-4" />
                Biglietti
                <ExternalLinkIcon />
              </a>
            )}
          </p>
        )}
        <QField id="ev-title" label="Titolo">
          <input id="ev-title" data-autofocus value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} required className="q-input" placeholder="Es. Cena con Giulia" />
        </QField>
        <label className="flex min-h-11 cursor-pointer items-center justify-between gap-3">
          <span className="t-body">Tutto il giorno</span>
          <span className="relative inline-block h-[31px] w-[51px] shrink-0 rounded-full has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-ink">
            <input type="checkbox" role="switch" checked={allDay} onChange={(e) => setAllDay(e.target.checked)} className="peer absolute inset-0 z-10 m-0 size-full cursor-pointer opacity-0" />
            <span aria-hidden="true" className="absolute inset-0 rounded-full bg-ink/15 transition-colors duration-200 peer-checked:bg-ink" />
            <span
              aria-hidden="true"
              className="absolute top-0.5 left-0.5 size-[27px] rounded-full bg-white shadow-[0_1px_3px_rgb(29_27_25/0.3)] transition-transform duration-200 ease-out-strong peer-checked:translate-x-5"
            />
          </span>
        </label>
        <QField id="ev-date" label="Data">
          <input id="ev-date" type="date" value={date} onChange={(e) => setDate(e.target.value)} required className="q-input" />
        </QField>
        {!allDay && (
          <div className="grid grid-cols-2 gap-3">
            <QField id="ev-start" label="Inizio">
              <input id="ev-start" type="time" value={start} onChange={(e) => setStart(e.target.value)} required className="q-input tabular-nums" />
            </QField>
            <QField id="ev-end" label="Fine">
              <input id="ev-end" type="time" value={end} onChange={(e) => setEnd(e.target.value)} required className="q-input tabular-nums" />
            </QField>
          </div>
        )}
        <QField id="ev-loc" label="Luogo">
          <input id="ev-loc" value={location} onChange={(e) => setLocation(e.target.value)} maxLength={300} className="q-input" />
        </QField>
        <QField id="ev-notes" label="Note">
          <textarea id="ev-notes" value={notes} onChange={(e) => setNotes(e.target.value)} rows={3} maxLength={4000} className="q-input field-sizing-content h-auto! min-h-24 py-3!" />
        </QField>
        <div className="flex flex-col gap-2">
          <span className="t-label" id="ev-color-label">
            Colore
          </span>
          <div role="radiogroup" aria-labelledby="ev-color-label" className="flex gap-2">
            {EVENT_PALETTE.map((c) => (
              <button
                key={c.value}
                type="button"
                role="radio"
                aria-checked={color === c.value}
                aria-label={c.name}
                onClick={() => setColor(c.value)}
                className="press q-focus flex size-11 items-center justify-center rounded-full"
              >
                <span
                  className={`flex size-8 items-center justify-center rounded-full text-white ${color === c.value ? "ring-2 ring-ink ring-offset-2 ring-offset-quartz-50" : ""}`}
                  style={{ background: c.value }}
                >
                  {color === c.value && <CheckIcon className="size-4" />}
                </span>
              </button>
            ))}
          </div>
        </div>
      </form>
    </QSheet>
  );
}
