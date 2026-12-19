"use client";
import { useRouter } from "next/navigation";
import { useState, useTransition, type FormEvent } from "react";
import { CityPicker, type LocationValue } from "@/components/onboarding/CityPicker";
import { RadiusSlider } from "@/components/onboarding/RadiusSlider";
import { useToast } from "@/components/ui/Toast";
import { updateProfile } from "@/lib/actions/profile";
import type { Profile } from "@/lib/data/types";
import { SaveBar } from "./SaveBar";

export function ZoneForm({ profile }: { profile: Profile }) {
  const router = useRouter();
  const toast = useToast();
  const [loc, setLoc] = useState<LocationValue | null>(
    profile.homeLat !== null && profile.homeLng !== null
      ? { lat: profile.homeLat, lng: profile.homeLng, label: profile.homeLabel ?? "Posizione attuale" }
      : null,
  );
  const [radius, setRadius] = useState(profile.radiusKm);
  const [error, setError] = useState<string | null>(null);
  const [pending, start] = useTransition();

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!loc) return setError("Scegli una città o usa la tua posizione.");
    setError(null);
    start(async () => {
      const res = await updateProfile({
        interests: profile.interests,
        homeLat: loc.lat,
        homeLng: loc.lng,
        homeLabel: loc.label,
        radiusKm: radius,
        displayName: profile.displayName,
      });
      if (res.ok) {
        toast("Zona aggiornata");
        router.push("/settings");
      } else setError(res.error);
    });
  };

  return (
    <form onSubmit={submit} className="flex flex-1 flex-col">
      <div className="flex flex-1 flex-col gap-8 px-5 pb-8">
        <CityPicker value={loc} onChange={(v) => { setLoc(v); setError(null); }} />
        <section className="flex flex-col gap-4 border-t border-line pt-8">
          <h2 className="t-title">Fin dove arrivi?</h2>
          <RadiusSlider value={radius} onChange={setRadius} />
        </section>
      </div>
      <SaveBar pending={pending} error={error} />
    </form>
  );
}
