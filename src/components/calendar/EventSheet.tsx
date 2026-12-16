"use client";
import { useState } from "react";
import { Button } from "@/components/ui/Button";
import { Field, inputClass } from "@/components/ui/Field";
import { Sheet } from "@/components/ui/Sheet";
import { createEvent, deleteEvent, updateEvent } from "@/lib/actions/events";
import type { PersonalEvent } from "@/lib/data/types";
import { localDateKey, romeTime } from "@/lib/dates";
import { EVENT_COLORS } from "@/lib/schemas";
import { isTicketUrl } from "./helpers";

export interface EventDraft {
  event: PersonalEvent | null;
  date: string;
}

const COLOR_NAMES = ["Azzurro", "Viola", "Verde", "Rosa", "Ambra"];

export function EventSheet({ draft, onClose, onSaved }: { draft: EventDraft | null; onClose: () => void; onSaved: (msg: string) => void }) {
  return (
    <Sheet open={!!draft} onClose={onClose} title={draft?.event ? "Modifica evento" : "Nuovo evento"}>
      {draft && <EventForm key={draft.event?.id ?? `new-${draft.date}`} draft={draft} onClose={onClose} onSaved={onSaved} />}
    </Sheet>
  );
}

function EventForm({ draft, onClose, onSaved }: { draft: EventDraft; onClose: () => void; onSaved: (msg: string) => void }) {
  const ev = draft.event;
  const [title, setTitle] = useState(ev?.title ?? "");
  const [allDay, setAllDay] = useState(ev?.allDay ?? false);
  const [date, setDate] = useState(ev ? localDateKey(ev.startsAt) : draft.date);
  const [start, setStart] = useState(ev && !ev.allDay ? romeTime(ev.startsAt) : "09:00");
  const [end, setEnd] = useState(ev && !ev.allDay ? romeTime(ev.endsAt) : "10:00");
  const [location, setLocation] = useState(ev?.location ?? "");
  const [notes, setNotes] = useState(ev?.notes ?? "");
  const [color, setColor] = useState(ev?.color ?? EVENT_COLORS[0]);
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
    if (!res.ok) return setError("Impossibile eliminare l'evento");
    onSaved("Evento eliminato");
    onClose();
  };

  return (
    <form onSubmit={save} className="flex flex-col gap-5" noValidate>
      {ev?.source && (
        <p className="flex items-center gap-3 text-xs text-white/55">
          <span className="rounded-full border border-accent/30 px-2 py-0.5 text-[10px] text-accent">da Orbit</span>
          {isTicketUrl(ev.notes) && (
            <a href={ev.notes} target="_blank" rel="noopener noreferrer" className="focus-ring text-accent underline-offset-4 hover:underline">
              Biglietti
            </a>
          )}
        </p>
      )}
      <Field label="Titolo" htmlFor="ev-title">
        <input id="ev-title" data-autofocus value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} required className={inputClass} placeholder="Es. Cena con Giulia" />
      </Field>
      <label className="flex min-h-11 cursor-pointer items-center justify-between gap-3 text-sm">
        <span>Tutto il giorno</span>
        <input type="checkbox" role="switch" checked={allDay} onChange={(e) => setAllDay(e.target.checked)} className="focus-ring size-6 accent-[#a8d8ff]" />
      </label>
      <Field label="Data" htmlFor="ev-date">
        <input id="ev-date" type="date" value={date} onChange={(e) => setDate(e.target.value)} required className={inputClass} />
      </Field>
      {!allDay && (
        <div className="grid grid-cols-2 gap-3">
          <Field label="Inizio" htmlFor="ev-start">
            <input id="ev-start" type="time" value={start} onChange={(e) => setStart(e.target.value)} required className={inputClass} />
          </Field>
          <Field label="Fine" htmlFor="ev-end">
            <input id="ev-end" type="time" value={end} onChange={(e) => setEnd(e.target.value)} required className={inputClass} />
          </Field>
        </div>
      )}
      <Field label="Luogo" htmlFor="ev-loc">
        <input id="ev-loc" value={location} onChange={(e) => setLocation(e.target.value)} maxLength={300} className={inputClass} />
      </Field>
      <Field label="Note" htmlFor="ev-notes">
        <textarea id="ev-notes" value={notes} onChange={(e) => setNotes(e.target.value)} rows={3} maxLength={4000} className={`${inputClass} py-3`} />
      </Field>
      <div className="flex flex-col gap-2">
        <span className="label-caps" id="ev-color-label">
          Colore
        </span>
        <div role="radiogroup" aria-labelledby="ev-color-label" className="flex gap-2">
          {EVENT_COLORS.map((c, i) => (
            <button
              key={c}
              type="button"
              role="radio"
              aria-checked={color === c}
              aria-label={COLOR_NAMES[i]}
              onClick={() => setColor(c)}
              className="focus-ring flex size-11 items-center justify-center rounded-full"
            >
              <span className={`size-7 rounded-full transition ${color === c ? "ring-2 ring-white ring-offset-2 ring-offset-[#0b0d14]" : ""}`} style={{ background: c }} />
            </button>
          ))}
        </div>
      </div>

      {error && (
        <p role="alert" className="text-sm text-rose-300">
          {error}
        </p>
      )}

      {confirming ? (
        <div className="flex flex-col gap-3 rounded-2xl border border-rose-300/20 bg-rose-400/5 p-4">
          <p className="text-sm">Eliminare questo evento?</p>
          <div className="flex gap-3">
            <Button variant="danger" className="flex-1" onClick={remove} disabled={busy}>
              Sì, elimina
            </Button>
            <Button className="flex-1" onClick={() => setConfirming(false)}>
              Annulla
            </Button>
          </div>
        </div>
      ) : (
        <div className="flex gap-3">
          {ev && (
            <Button variant="danger" onClick={() => setConfirming(true)} disabled={busy}>
              Elimina
            </Button>
          )}
          <Button type="submit" variant="primary" className="flex-1" disabled={busy}>
            Salva
          </Button>
        </div>
      )}
    </form>
  );
}
