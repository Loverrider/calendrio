"use client";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { useEffect, useMemo, useRef, useState, useTransition } from "react";
import { ChevronLeftIcon } from "@/components/ui/quartz/Icons";
import { QButton } from "@/components/ui/quartz/QButton";
import { completeOnboarding } from "@/lib/actions/follows";
import type { FollowCategory, FollowInput, OnboardingPayload } from "@/lib/contracts";
import { getTopic } from "@/lib/topics";
import { CategoryStep } from "./CategoryStep";
import { ChapterStep } from "./ChapterStep";
import { CityPicker, type LocationValue } from "./CityPicker";
import { RadiusSlider } from "./RadiusSlider";
import { buildSteps, chapterKeys, MAX_FOLLOWS, validateWho, type WhoData, type WhoErrors } from "./model";
import { WhoStep } from "./WhoStep";

const EASE = [0.23, 1, 0.32, 1] as const;

function stepCaption(kind: string) {
  if (kind === "who") return "Passo 1 di 2 · Chi sei";
  if (kind === "where") return "Passo 2 di 2 · Zona";
  return "Passo 2 di 2 · Interessi";
}

export function Wizard({ initialFirstName = "", initialLastName = "" }: { initialFirstName?: string; initialLastName?: string }) {
  const reduce = useReducedMotion();
  const [index, setIndex] = useState(0);
  const [dir, setDir] = useState(1);
  const [who, setWho] = useState<WhoData>({ firstName: initialFirstName, lastName: initialLastName, birthDate: "" });
  const [whoErrors, setWhoErrors] = useState<WhoErrors>({});
  const [roots, setRoots] = useState<string[]>([]);
  const [children, setChildren] = useState<string[]>([]);
  const [follows, setFollows] = useState<FollowInput[]>([]);
  const [rootError, setRootError] = useState<string | null>(null);
  const [loc, setLoc] = useState<LocationValue | null>(null);
  const [locError, setLocError] = useState<string | null>(null);
  const [radius, setRadius] = useState(50);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [pending, start] = useTransition();
  const focusHeading = useRef(false);
  const stepRef = useRef<HTMLDivElement>(null);

  const steps = useMemo(() => buildSteps(roots), [roots]);
  const at = Math.min(index, steps.length - 1);
  const step = steps[at];
  const isLast = at === steps.length - 1;
  const progress = (at + 1) / steps.length;

  useEffect(() => {
    window.scrollTo(0, 0);
  }, [at]);

  const go = (to: number) => {
    setDir(to > at ? 1 : -1);
    focusHeading.current = true;
    setIndex(to);
  };

  const toggleRoot = (key: string) => {
    setRootError(null);
    if (roots.includes(key)) {
      const topic = getTopic(key);
      const childKeys = (topic?.children ?? []).map((c) => c.key);
      setRoots(roots.filter((k) => k !== key));
      setChildren(children.filter((k) => !childKeys.includes(k)));
      setFollows(follows.filter((f) => f.category !== key));
    } else {
      setRoots([...roots, key]);
    }
  };
  const toggleChild = (key: string) => setChildren((c) => (c.includes(key) ? c.filter((k) => k !== key) : [...c, key]));
  const addFollow = (input: FollowInput) => setFollows((f) => (f.length >= MAX_FOLLOWS ? f : [...f, input]));
  const removeFollow = (category: FollowCategory, name: string) => setFollows((f) => f.filter((x) => !(x.category === category && x.name === name)));

  const finish = (location: LocationValue) => {
    setSubmitError(null);
    const payload: OnboardingPayload = {
      firstName: who.firstName.trim(),
      lastName: who.lastName.trim(),
      birthDate: who.birthDate,
      interests: [...roots, ...children],
      homeLat: location.lat,
      homeLng: location.lng,
      homeLabel: location.label,
      radiusKm: radius,
      follows,
    };
    start(async () => {
      try {
        const res = await completeOnboarding(payload);
        if (res && !res.ok) setSubmitError(res.error);
      } catch {
        setSubmitError("Qualcosa è andato storto. Riprova.");
      }
    });
  };

  const next = () => {
    if (step.kind === "who") {
      const errors = validateWho(who);
      setWhoErrors(errors);
      const first = (["firstName", "lastName", "birthDate"] as const).find((k) => errors[k]);
      if (first) {
        document.getElementById({ firstName: "first-name", lastName: "last-name", birthDate: "birth-date" }[first])?.focus();
        return;
      }
    } else if (step.kind === "interests") {
      if (roots.length === 0) {
        setRootError("Scegli almeno una categoria.");
        return;
      }
    } else if (step.kind === "where") {
      if (!loc) {
        setLocError("Scegli una città o usa la tua posizione.");
        return;
      }
      finish(loc);
      return;
    }
    go(at + 1);
  };

  const chapters = chapterKeys(roots);
  const dx = reduce ? 0 : 24;

  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-[420px] flex-col sm:my-10 sm:min-h-[640px] sm:quartz-card sm:overflow-clip">
      <header className="sticky top-0 z-30 bg-quartz-100/85 px-3 pt-[max(0.5rem,env(safe-area-inset-top))] pb-2 backdrop-blur-xl sm:bg-white/70">
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => go(at - 1)}
            disabled={pending}
            aria-label="Indietro"
            aria-hidden={at === 0}
            tabIndex={at === 0 ? -1 : 0}
            className={`press q-focus flex size-11 shrink-0 items-center justify-center rounded-full text-ink ${at === 0 ? "invisible" : ""}`}
          >
            <ChevronLeftIcon />
          </button>
          <div className="flex min-w-0 flex-1 flex-col gap-1.5 pr-2">
            <div
              role="progressbar"
              aria-label="Avanzamento"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={Math.round(progress * 100)}
              className="h-1 overflow-hidden rounded-full bg-ink/10"
            >
              <div
                className="q-progress h-full origin-left rounded-full bg-ink transition-transform duration-[260ms] ease-out-strong"
                style={{ transform: `scaleX(${progress})` }}
              />
            </div>
            <p className="t-caption">{stepCaption(step.kind)}</p>
          </div>
        </div>
      </header>

      <div className="flex-1 px-5 pt-4 pb-8">
        <AnimatePresence mode="wait" initial={false}>
          <motion.div
            key={at}
            ref={stepRef}
            initial={{ opacity: 0, x: dx * dir }}
            animate={{ opacity: 1, x: 0, transition: { duration: 0.26, ease: EASE } }}
            exit={{ opacity: 0, x: -dx * dir * 0.5, transition: { duration: 0.12, ease: EASE } }}
            onAnimationComplete={(def) => {
              if (focusHeading.current && typeof def === "object" && "opacity" in def && def.opacity === 1) {
                focusHeading.current = false;
                // mai rubare il focus a un campo del nuovo passo in cui l'utente sta già scrivendo
                const active = document.activeElement;
                const inStep = active && active !== document.body && stepRef.current?.contains(active);
                if (!inStep) document.querySelector<HTMLElement>("[data-step-heading]")?.focus({ preventScroll: true });
              }
            }}
          >
            {step.kind === "who" && <WhoStep value={who} errors={whoErrors} onChange={(v) => setWho(v)} />}
            {step.kind === "interests" && <CategoryStep value={roots} error={rootError} onToggle={toggleRoot} />}
            {step.kind === "chapter" && (
              <ChapterStep
                topicKey={step.key}
                index={chapters.indexOf(step.key) + 1}
                count={chapters.length}
                selectedChildren={children}
                follows={follows.filter((f) => f.category === step.key)}
                totalFollows={follows.length}
                onToggleChild={toggleChild}
                onAddFollow={addFollow}
                onRemoveFollow={removeFollow}
              />
            )}
            {step.kind === "where" && (
              <div className="flex flex-col gap-8">
                <div className="flex flex-col gap-2">
                  <h1 data-step-heading tabIndex={-1} className="t-display outline-none">
                    Da dove parti?
                  </h1>
                  <p className="t-body text-ink-2">Serve per trovare eventi vicino a te.</p>
                </div>
                <CityPicker
                  value={loc}
                  onChange={(v) => {
                    setLoc(v);
                    setLocError(null);
                  }}
                  error={locError}
                />
                <section className="flex flex-col gap-4 border-t border-line pt-8">
                  <h2 className="t-title">Fin dove arrivi?</h2>
                  <RadiusSlider value={radius} onChange={setRadius} />
                </section>
              </div>
            )}
          </motion.div>
        </AnimatePresence>
      </div>

      <div className="sticky bottom-0 z-30 flex flex-col gap-2 bg-quartz-100/90 px-5 pt-3 pb-[max(1rem,env(safe-area-inset-bottom))] backdrop-blur-xl sm:bg-white/70">
        {submitError && (
          <p role="alert" className="t-caption text-danger">
            {submitError}
          </p>
        )}
        <QButton onClick={next} disabled={pending} className="w-full">
          {pending ? "Un attimo…" : isLast ? "Apri il calendario" : "Avanti"}
        </QButton>
      </div>
    </main>
  );
}
