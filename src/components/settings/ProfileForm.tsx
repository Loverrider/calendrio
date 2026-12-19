"use client";
import { useRouter } from "next/navigation";
import { useMemo, useState, useTransition, type FormEvent } from "react";
import { fieldAria, QField } from "@/components/ui/quartz/QField";
import { useToast } from "@/components/ui/Toast";
import { maxBirthDate, MIN_BIRTH_DATE, validateWho, type WhoData, type WhoErrors } from "@/components/onboarding/model";
import { updateIdentity } from "@/lib/actions/profile";
import { SaveBar } from "./SaveBar";

export function ProfileForm({ initial }: { initial: WhoData }) {
  const router = useRouter();
  const toast = useToast();
  const [who, setWho] = useState(initial);
  const [errors, setErrors] = useState<WhoErrors>({});
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [pending, start] = useTransition();
  const max = useMemo(() => maxBirthDate(), []);
  const set = (patch: Partial<WhoData>) => setWho((w) => ({ ...w, ...patch }));

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const found = validateWho(who);
    setErrors(found);
    setSubmitError(null);
    if (Object.keys(found).length > 0) return;
    start(async () => {
      const res = await updateIdentity({ firstName: who.firstName, lastName: who.lastName, birthDate: who.birthDate });
      if (res.ok) {
        toast("Profilo aggiornato");
        router.push("/settings");
      } else setSubmitError(res.error);
    });
  };

  return (
    <form onSubmit={submit} noValidate className="flex flex-1 flex-col">
      <div className="flex flex-1 flex-col gap-4 px-5 pb-8">
        <QField id="first-name" label="Nome" error={errors.firstName}>
          <input
            {...fieldAria("first-name", errors.firstName)}
            value={who.firstName}
            onChange={(e) => set({ firstName: e.target.value })}
            type="text"
            autoComplete="given-name"
            autoCapitalize="words"
            autoCorrect="off"
            maxLength={60}
            className="q-input"
          />
        </QField>
        <QField id="last-name" label="Cognome" error={errors.lastName}>
          <input
            {...fieldAria("last-name", errors.lastName)}
            value={who.lastName}
            onChange={(e) => set({ lastName: e.target.value })}
            type="text"
            autoComplete="family-name"
            autoCapitalize="words"
            autoCorrect="off"
            maxLength={60}
            className="q-input"
          />
        </QField>
        <QField id="birth-date" label="Data di nascita" error={errors.birthDate}>
          <input
            {...fieldAria("birth-date", errors.birthDate)}
            value={who.birthDate}
            onChange={(e) => set({ birthDate: e.target.value })}
            type="date"
            min={MIN_BIRTH_DATE}
            max={max}
            autoComplete="bday"
            suppressHydrationWarning
            className="q-input text-left"
          />
        </QField>
      </div>
      <SaveBar pending={pending} error={submitError} />
    </form>
  );
}
