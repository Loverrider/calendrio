"use client";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { useState, useTransition } from "react";
import { Button } from "@/components/ui/Button";
import { Field, inputClass } from "@/components/ui/Field";
import { GlassPanel } from "@/components/ui/GlassPanel";
import { completeOnboarding } from "@/lib/actions/profile";
import { InterestPicker } from "./InterestPicker";
import { LocationPicker, type LocationValue } from "./LocationPicker";
import { RadiusPicker } from "./RadiusPicker";

const TITLES = ["Cosa ti accende?", "Dove sei?", "Quanto lontano?"];
const SUBS = ["Scegli le categorie che ti interessano.", "Serve per trovare eventi vicino a te.", "Fin dove sei disposto a viaggiare?"];

export function Wizard() {
  const reduce = useReducedMotion();
  const [step, setStep] = useState(0);
  const [dir, setDir] = useState(1);
  const [interests, setInterests] = useState<string[]>([]);
  const [loc, setLoc] = useState<LocationValue | null>(null);
  const [radius, setRadius] = useState(50);
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, start] = useTransition();

  const canNext = step === 0 ? interests.length > 0 : step === 1 ? !!loc : true;
  const go = (n: number) => {
    setDir(n > step ? 1 : -1);
    setStep(n);
  };
  const finish = () => {
    if (!loc) return;
    setError(null);
    start(async () => {
      const res = await completeOnboarding({
        interests,
        homeLat: loc.lat,
        homeLng: loc.lng,
        homeLabel: loc.label,
        radiusKm: radius,
        displayName: name.trim() || null,
      });
      if (res && !res.ok) setError(res.error);
    });
  };

  const slide = reduce ? { opacity: 0 } : { opacity: 0, x: 40 * dir };

  return (
    <GlassPanel className="flex w-full max-w-xl flex-col gap-8 p-6 sm:p-10">
      <div className="flex items-center justify-between">
        <span className="label-caps">Orbit · Passo {step + 1} di 3</span>
        <div className="flex gap-2" role="progressbar" aria-valuemin={1} aria-valuemax={3} aria-valuenow={step + 1} aria-label="Avanzamento">
          {[0, 1, 2].map((i) => (
            <span key={i} className={`size-2 rounded-full transition-colors ${i === step ? "bg-accent" : i < step ? "bg-white/50" : "bg-white/15"}`} />
          ))}
        </div>
      </div>
      <AnimatePresence mode="wait" initial={false}>
        <motion.div
          key={step}
          initial={slide}
          animate={{ opacity: 1, x: 0 }}
          exit={reduce ? { opacity: 0 } : { opacity: 0, x: -40 * dir }}
          transition={reduce ? { duration: 0 } : { type: "spring", stiffness: 260, damping: 30 }}
          className="flex min-h-[22rem] flex-col gap-6"
        >
          <div>
            <h1 className="text-3xl font-light tracking-tight">{TITLES[step]}</h1>
            <p className="mt-2 text-sm text-white/55">{SUBS[step]}</p>
          </div>
          {step === 0 && <InterestPicker value={interests} onChange={setInterests} />}
          {step === 1 && <LocationPicker value={loc} onChange={setLoc} />}
          {step === 2 && (
            <div className="flex flex-col gap-8">
              <RadiusPicker value={radius} onChange={setRadius} />
              <Field label="Come ti chiami? (facoltativo)" htmlFor="display-name">
                <input id="display-name" value={name} maxLength={60} onChange={(e) => setName(e.target.value)} className={inputClass} placeholder="Il tuo nome" autoComplete="given-name" />
              </Field>
            </div>
          )}
        </motion.div>
      </AnimatePresence>
      {error && (
        <p role="alert" className="text-sm text-rose-300">
          {error}
        </p>
      )}
      <div className="flex items-center justify-between gap-3">
        <Button variant="ghost" onClick={() => go(step - 1)} disabled={step === 0 || pending} className={step === 0 ? "invisible" : ""}>
          Indietro
        </Button>
        {step < 2 ? (
          <Button variant="primary" onClick={() => go(step + 1)} disabled={!canNext}>
            Avanti
          </Button>
        ) : (
          <Button variant="primary" onClick={finish} disabled={pending || !canNext}>
            {pending ? "Un attimo…" : "Fine"}
          </Button>
        )}
      </div>
    </GlassPanel>
  );
}
