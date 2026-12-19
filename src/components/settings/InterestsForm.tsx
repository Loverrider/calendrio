"use client";
import { useRouter } from "next/navigation";
import { useState, useTransition, type FormEvent } from "react";
import { CategoryStep } from "@/components/onboarding/CategoryStep";
import { QChip } from "@/components/ui/quartz/QChip";
import { useToast } from "@/components/ui/Toast";
import { updateProfile } from "@/lib/actions/profile";
import type { Profile } from "@/lib/data/types";
import { getTopic, TOPICS } from "@/lib/topics";
import { SaveBar } from "./SaveBar";

export function InterestsForm({ profile }: { profile: Profile }) {
  const router = useRouter();
  const toast = useToast();
  const [roots, setRoots] = useState(() => profile.interests.filter((k) => !k.includes(".")));
  const [children, setChildren] = useState(() => profile.interests.filter((k) => k.includes(".")));
  const [error, setError] = useState<string | null>(null);
  const [pending, start] = useTransition();

  const toggleRoot = (key: string) => {
    setError(null);
    if (roots.includes(key)) {
      setRoots(roots.filter((k) => k !== key));
      setChildren(children.filter((k) => !k.startsWith(`${key}.`)));
    } else setRoots([...roots, key]);
  };
  const toggleChild = (key: string) => setChildren((c) => (c.includes(key) ? c.filter((k) => k !== key) : [...c, key]));

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (roots.length === 0) return setError("Scegli almeno una categoria.");
    if (profile.homeLat === null || profile.homeLng === null || !profile.homeLabel) return setError("Imposta prima la tua zona.");
    const { homeLat, homeLng, homeLabel } = profile;
    setError(null);
    start(async () => {
      const res = await updateProfile({
        interests: [...roots, ...children],
        homeLat,
        homeLng,
        homeLabel,
        radiusKm: profile.radiusKm,
        displayName: profile.displayName,
      });
      if (res.ok) {
        toast("Interessi aggiornati");
        router.push("/settings");
      } else setError(res.error);
    });
  };

  const withChildren = TOPICS.filter((t) => roots.includes(t.key) && (t.children?.length ?? 0) > 0);

  return (
    <form onSubmit={submit} className="flex flex-1 flex-col">
      <div className="flex flex-1 flex-col gap-8 px-5 pb-8">
        <CategoryStep value={roots} error={null} onToggle={toggleRoot} intro={false} />
        {withChildren.map((t) => (
          <section key={t.key} className="flex flex-col gap-4 border-t border-line pt-8" aria-labelledby={`sub-${t.key}`}>
            <h2 id={`sub-${t.key}`} className="t-title">
              {getTopic(t.key)?.label}
            </h2>
            <div className="flex flex-wrap gap-2" role="group" aria-label={`Sottogeneri di ${t.label}`}>
              {t.children?.map((c) => (
                <QChip key={c.key} pressed={children.includes(c.key)} onClick={() => toggleChild(c.key)}>
                  {c.label}
                </QChip>
              ))}
            </div>
          </section>
        ))}
      </div>
      <SaveBar pending={pending} error={error} />
    </form>
  );
}
