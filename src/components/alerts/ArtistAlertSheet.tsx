"use client";
import { format, parseISO } from "date-fns";
import { it } from "date-fns/locale";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Avatar } from "@/components/ui/quartz/Avatar";
import { CalendarIcon, PinIcon } from "@/components/ui/quartz/Icons";
import { QButton } from "@/components/ui/quartz/QButton";
import { QSheet, SheetDetail } from "@/components/ui/quartz/QSheet";
import { getArtistAlerts, respondToAlert } from "@/lib/actions/follows";
import type { ArtistAlert } from "@/lib/contracts";

const LATER_KEY = "orbit:alerts-later";

function whenLabel(a: ArtistAlert): string {
  if (a.allDay) return format(parseISO(a.localDate), "EEEE d MMMM", { locale: it });
  return format(parseISO(a.startsAt), "EEEE d MMMM, HH:mm", { locale: it });
}

/** Avviso "qualcuno che segui è vicino a te", uno alla volta, come foglio dal basso. Non rompe mai il calendario. */
export function ArtistAlertSheet() {
  const router = useRouter();
  const [alerts, setAlerts] = useState<ArtistAlert[]>([]);
  const [total, setTotal] = useState(0);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        if (sessionStorage.getItem(LATER_KEY)) return;
        const res = await getArtistAlerts();
        if (cancelled || !res.alerts.length) return;
        setAlerts(res.alerts);
        setTotal(res.alerts.length);
        setOpen(true);
      } catch {
        // gli avvisi sono un extra: se falliscono il calendario resta com'è
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const later = () => {
    try {
      sessionStorage.setItem(LATER_KEY, "1");
    } catch {
      // storage non disponibile: l'avviso riapparirà al prossimo caricamento
    }
    setOpen(false);
  };

  const current = alerts[0];

  const respond = async (action: "added" | "dismissed") => {
    if (!current || busy) return;
    setBusy(true);
    setError(null);
    try {
      const res = await respondToAlert(current.id, action);
      if (!res.ok) {
        setError(res.error);
        return;
      }
      if (action === "added") router.refresh();
      const rest = alerts.slice(1);
      setAlerts(rest);
      if (rest.length === 0) setOpen(false);
    } catch {
      setError("Qualcosa è andato storto. Riprova.");
    } finally {
      setBusy(false);
    }
  };

  const venue = current ? [current.venueName, current.city].filter(Boolean).join(" · ") : "";

  return (
    <QSheet
      open={open && !!current}
      onClose={later}
      zIndex={60}
      title={current?.eventTitle ?? ""}
      eyebrow={
        current && (
          <div className="flex items-center justify-between gap-3">
            <div className="flex min-w-0 items-center gap-3">
              <Avatar name={current.followName} imageUrl={current.followImageUrl} kind={current.followKind} size={40} />
              <p className="min-w-0">{current.followName} è vicino a te</p>
            </div>
            {total > 1 && (
              <p aria-live="polite" className="shrink-0 tabular-nums">
                {total - alerts.length + 1} di {total}
              </p>
            )}
          </div>
        )
      }
      footer={
        <div className="flex flex-col gap-2">
          {error && (
            <p role="alert" className="t-caption text-danger">
              {error}
            </p>
          )}
          <QButton data-autofocus onClick={() => respond("added")} disabled={busy} className="w-full">
            {busy ? "Un attimo…" : "Aggiungi al calendario"}
          </QButton>
          <QButton variant="secondary" onClick={() => respond("dismissed")} disabled={busy} className="w-full">
            Non mi interessa
          </QButton>
          <QButton variant="ghost" onClick={later} className="self-center">
            Più tardi
          </QButton>
        </div>
      }
    >
      {current && (
        <dl className="flex flex-col gap-3 pt-1">
          <SheetDetail icon={<CalendarIcon />} label="Quando">
            <span className="first-letter:uppercase">{whenLabel(current)}</span>
          </SheetDetail>
          <SheetDetail icon={<PinIcon />} label="Dove">
            {[venue, `a ${current.distanceKm} km da te`].filter(Boolean).join(" · ")}
          </SheetDetail>
        </dl>
      )}
    </QSheet>
  );
}
