"use client";
import { useId, useMemo, useState } from "react";
import { QButton } from "@/components/ui/quartz/QButton";
import { QChip } from "@/components/ui/quartz/QChip";
import { QField } from "@/components/ui/quartz/QField";
import { CITIES } from "@/lib/cities";

export interface LocationValue {
  lat: number;
  lng: number;
  label: string;
}

export function CityPicker({ value, onChange, error }: { value: LocationValue | null; onChange: (v: LocationValue) => void; error?: string | null }) {
  const [query, setQuery] = useState("");
  const [geoState, setGeoState] = useState<"idle" | "loading" | "denied" | "unsupported">("idle");
  const searchId = useId();
  const list = useMemo(() => {
    const q = query.trim().toLowerCase();
    return q ? CITIES.filter((c) => c.name.toLowerCase().includes(q)) : CITIES;
  }, [query]);

  const locate = () => {
    if (!("geolocation" in navigator)) {
      setGeoState("unsupported");
      return;
    }
    setGeoState("loading");
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setGeoState("idle");
        onChange({
          lat: Math.round(pos.coords.latitude * 10000) / 10000,
          lng: Math.round(pos.coords.longitude * 10000) / 10000,
          label: "Posizione attuale",
        });
      },
      () => setGeoState("denied"),
      { timeout: 10_000, maximumAge: 300_000 },
    );
  };

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-col gap-2">
        <QButton variant="secondary" onClick={locate} disabled={geoState === "loading"} className="w-full">
          {geoState === "loading" ? "Cerco la posizione…" : "Usa la mia posizione"}
        </QButton>
        {geoState === "denied" && (
          <p role="alert" className="t-caption">
            Non riesco a leggere la posizione: scegli una città qui sotto.
          </p>
        )}
        {geoState === "unsupported" && (
          <p role="alert" className="t-caption">
            Geolocalizzazione non disponibile: scegli una città.
          </p>
        )}
      </div>
      <QField id={searchId} label="Cerca città">
        <input
          id={searchId}
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          autoComplete="off"
          autoCapitalize="words"
          autoCorrect="off"
          enterKeyHint="search"
          className="q-input"
        />
      </QField>
      <div className="-m-1 flex max-h-52 flex-wrap gap-2 overflow-y-auto overscroll-contain p-1" role="group" aria-label="Città">
        {list.map((c) => (
          <QChip key={c.name} pressed={value?.label === c.name} onClick={() => onChange({ lat: c.lat, lng: c.lng, label: c.name })}>
            {c.name}
          </QChip>
        ))}
        {list.length === 0 && <p className="t-caption">Nessuna città trovata.</p>}
      </div>
      <div aria-live="polite">
        {value && (
          <p className="t-body">
            Parti da <span className="font-semibold">{value.label}</span>
          </p>
        )}
        {error && !value && (
          <p role="alert" className="t-caption text-danger">
            {error}
          </p>
        )}
      </div>
    </div>
  );
}
