"use client";
import { CalendarIcon, ExternalLinkIcon, PinIcon, TicketIcon } from "@/components/ui/quartz/Icons";
import { QButton } from "@/components/ui/quartz/QButton";
import { QSheet, SheetDetail } from "@/components/ui/quartz/QSheet";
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
  const venue = s ? [s.venueName, s.city].filter(Boolean).join(", ") : "";
  return (
    <QSheet
      open={!!s}
      onClose={onClose}
      title={s?.title ?? "Suggerimento"}
      footer={
        s && (
          <div className="flex flex-col gap-2">
            <QButton disabled={busy} onClick={() => onAccept(s)} className="w-full">
              Aggiungi al calendario
            </QButton>
            <QButton variant="secondary" disabled={busy} onClick={() => onDismiss(s)} className="w-full">
              Non mi interessa
            </QButton>
          </div>
        )
      }
    >
      {s && (
        <div className="flex flex-col gap-5">
          {s.imageUrl && (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={s.imageUrl} alt="" width={440} height={176} className="h-44 w-full rounded-2xl object-cover" loading="lazy" />
          )}
          <div className="flex flex-col items-start gap-2">
            <span className="rounded-full bg-rose-quartz/70 px-2.5 py-0.5 text-xs font-medium text-ink">Per te</span>
            <p className="t-body text-ink-2">{s.reason}</p>
          </div>
          <dl className="flex flex-col gap-3">
            <SheetDetail icon={<CalendarIcon />} label="Quando">
              <span className="first-letter:uppercase">{longDateTime(s.startsAt, s.allDay)}</span>
            </SheetDetail>
            <SheetDetail icon={<PinIcon />} label="Dove">
              {[venue, s.distanceKm < 1 ? "meno di 1 km" : `${Math.round(s.distanceKm)} km da te`].filter(Boolean).join(" · ")}
            </SheetDetail>
            {s.priceMin !== null && (
              <SheetDetail icon={<TicketIcon />} label="Prezzo">
                da {s.currency === "EUR" || !s.currency ? "€" : `${s.currency} `}
                {Math.round(s.priceMin * 100) / 100}
              </SheetDetail>
            )}
          </dl>
          {s.url && (
            <a
              href={s.url}
              target="_blank"
              rel="noopener noreferrer"
              className="press q-focus inline-flex h-[52px] w-full items-center justify-center gap-2 rounded-2xl border border-line bg-white px-6 text-base font-semibold text-ink"
            >
              Biglietti
              <ExternalLinkIcon />
            </a>
          )}
        </div>
      )}
    </QSheet>
  );
}
