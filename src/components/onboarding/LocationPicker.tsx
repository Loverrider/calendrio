"use client";
import { useId, useMemo, useState } from "react";
import { Button } from "@/components/ui/Button";
import { Chip } from "@/components/ui/Chip";
import { inputClass } from "@/components/ui/Field";
import { CITIES } from "@/lib/cities";

export interface LocationValue {
  lat: number;
  lng: number;
  label: string;
}

export function LocationPicker({ value, onChange }: { value: LocationValue | null; onChange: (v: LocationValue) => void }) {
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
        <Button onClick={locate} disabled={geoState === "loading"} className="self-start">
          {geoState === "loading" ? "Cerco la posizione…" : "Usa la mia posizione"}
        </Button>
        {geoState === "denied" && (
          <p role="alert" className="text-sm text-amber-200/90">
            Non riesco a leggere la posizione: scegli una città qui sotto.
          </p>
        )}
        {geoState === "unsupported" && <p role="alert" className="text-sm text-amber-200/90">Geolocalizzazione non disponibile: scegli una città.</p>}
      </div>
      <div className="flex flex-col gap-2">
        <label htmlFor={searchId} className="label-caps">
          Oppure scegli una città
        </label>
        <input id={searchId} type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Cerca città…" aria-label="Cerca città" className={inputClass} autoComplete="off" />
      </div>
      <div className="flex max-h-60 flex-wrap gap-2 overflow-y-auto pr-1" role="group" aria-label="Città">
        {list.map((c) => (
          <Chip key={c.name} pressed={value?.label === c.name} onClick={() => onChange({ lat: c.lat, lng: c.lng, label: c.name })}>
            {c.name}
          </Chip>
        ))}
        {list.length === 0 && <p className="text-sm text-white/55">Nessuna città trovata.</p>}
      </div>
      {value && (
        <p className="text-sm text-white/65">
          Posizione scelta: <span className="text-accent">{value.label}</span>
        </p>
      )}
    </div>
  );
}
