"use client";
import { Button } from "@/components/ui/Button";
import { Sheet } from "@/components/ui/Sheet";
import { longDateTime } from "@/lib/dates";
import type { Suggestion } from "@/lib/ranking";

export function SuggestionSheet({
  suggestion: s,
  busy,
  onClose,
  onAccept,
  onDismiss,
}: {
  suggestion: Suggestion | null;
  busy: boolean;
  onClose: () => void;
  onAccept: (s: Suggestion) => void;
  onDismiss: (s: Suggestion) => void;
}) {
  return (
    <Sheet open={!!s} onClose={onClose} title={s?.title ?? "Suggerimento"}>
      {s && (
        <div className="flex flex-col gap-5">
          {s.imageUrl && (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={s.imageUrl} alt="" className="h-40 w-full rounded-2xl object-cover" loading="lazy" />
          )}
          <p className="label-caps !text-accent">Per te</p>
          <dl className="flex flex-col gap-3 text-sm">
            <div>
              <dt className="label-caps">Quando</dt>
              <dd className="mt-1 first-letter:uppercase">{longDateTime(s.startsAt, s.allDay)}</dd>
            </div>
            {(s.venueName || s.city) && (
              <div>
                <dt className="label-caps">Dove</dt>
                <dd className="mt-1">{[s.venueName, s.city].filter(Boolean).join(", ")}</dd>
              </div>
            )}
            <div>
              <dt className="label-caps">Distanza</dt>
              <dd className="mt-1">{s.distanceKm < 1 ? "meno di 1 km" : `${Math.round(s.distanceKm)} km da te`}</dd>
            </div>
            <div>
              <dt className="label-caps">Perché lo vedi</dt>
              <dd className="mt-1 text-white/70">{s.reason}</dd>
            </div>
            {s.priceMin !== null && (
              <div>
                <dt className="label-caps">Prezzo</dt>
                <dd className="mt-1">da {s.currency === "EUR" || !s.currency ? "€" : `${s.currency} `}{Math.round(s.priceMin * 100) / 100}</dd>
              </div>
            )}
          </dl>
          {s.url && (
            <a href={s.url} target="_blank" rel="noopener noreferrer" className="focus-ring min-h-11 self-start rounded-full border border-white/15 px-5 py-3 text-sm text-accent hover:bg-white/10">
              Biglietti
            </a>
          )}
          <div className="flex flex-col gap-3 sm:flex-row">
            <Button variant="primary" className="flex-1" disabled={busy} onClick={() => onAccept(s)}>
              Aggiungi al calendario
            </Button>
            <Button variant="ghost" className="flex-1" disabled={busy} onClick={() => onDismiss(s)}>
              Non mi interessa
            </Button>
          </div>
        </div>
      )}
    </Sheet>
  );
}
