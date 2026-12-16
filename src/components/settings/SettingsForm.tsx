"use client";
import { useState, useTransition } from "react";
import { InterestPicker } from "@/components/onboarding/InterestPicker";
import { LocationPicker, type LocationValue } from "@/components/onboarding/LocationPicker";
import { RadiusPicker } from "@/components/onboarding/RadiusPicker";
import { Button } from "@/components/ui/Button";
import { Field, inputClass } from "@/components/ui/Field";
import { GlassPanel } from "@/components/ui/GlassPanel";
import { useToast } from "@/components/ui/Toast";
import { updateProfile } from "@/lib/actions/profile";
import { resumeSuggestions } from "@/lib/actions/suggestions";
import type { Profile } from "@/lib/data/types";
import type { DensityLevel } from "@/lib/ranking";

const STATE_TEXT: Record<DensityLevel, string> = {
  high: "Attivi: ne vedi parecchi.",
  normal: "Attivi: frequenza normale.",
  low: "Attivi, ma più rari: ne hai scartati diversi.",
  paused: "In pausa: ne hai scartati molti.",
};

export function SettingsForm({ profile, level }: { profile: Profile; level: DensityLevel }) {
  const toast = useToast();
  const [interests, setInterests] = useState(profile.interests);
  const [loc, setLoc] = useState<LocationValue | null>(
    profile.homeLat !== null && profile.homeLng !== null ? { lat: profile.homeLat, lng: profile.homeLng, label: profile.homeLabel ?? "Posizione attuale" } : null,
  );
  const [radius, setRadius] = useState(profile.radiusKm);
  const [name, setName] = useState(profile.displayName ?? "");
  const [error, setError] = useState<string | null>(null);
  const [pending, start] = useTransition();
  const [resuming, startResume] = useTransition();

  const save = () => {
    if (!loc) return setError("Scegli una posizione");
    setError(null);
    start(async () => {
      const res = await updateProfile({ interests, homeLat: loc.lat, homeLng: loc.lng, homeLabel: loc.label, radiusKm: radius, displayName: name.trim() || null });
      if (res.ok) toast("Impostazioni salvate");
      else setError(res.error);
    });
  };

  return (
    <div className="flex flex-col gap-5">
      <GlassPanel className="flex flex-col gap-4 p-6">
        <h2 className="label-caps">Profilo</h2>
        <Field label="Nome" htmlFor="s-name">
          <input id="s-name" value={name} maxLength={60} onChange={(e) => setName(e.target.value)} className={inputClass} />
        </Field>
      </GlassPanel>
      <GlassPanel className="flex flex-col gap-4 p-6">
        <h2 className="label-caps">Interessi</h2>
        <InterestPicker value={interests} onChange={setInterests} />
      </GlassPanel>
      <GlassPanel className="flex flex-col gap-4 p-6">
        <h2 className="label-caps">Posizione</h2>
        <LocationPicker value={loc} onChange={setLoc} />
      </GlassPanel>
      <GlassPanel className="flex flex-col gap-4 p-6">
        <h2 className="label-caps">Raggio</h2>
        <RadiusPicker value={radius} onChange={setRadius} />
      </GlassPanel>
      {error && (
        <p role="alert" className="text-sm text-rose-300">
          {error}
        </p>
      )}
      <Button variant="primary" onClick={save} disabled={pending || interests.length === 0}>
        {pending ? "Salvo…" : "Salva modifiche"}
      </Button>

      <GlassPanel className="flex flex-col gap-4 p-6">
        <h2 className="label-caps">Suggerimenti</h2>
        <p className="text-sm text-white/70">{STATE_TEXT[level]}</p>
        <Button
          className="self-start"
          disabled={resuming}
          onClick={() =>
            startResume(async () => {
              await resumeSuggestions();
              toast("Suggerimenti riattivati");
            })
          }
        >
          Riattiva suggerimenti
        </Button>
      </GlassPanel>

      <form action="/auth/signout" method="post">
        <Button type="submit" variant="danger" className="w-full">
          Esci
        </Button>
      </form>
    </div>
  );
}
