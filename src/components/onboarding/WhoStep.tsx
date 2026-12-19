"use client";
import { useMemo } from "react";
import { fieldAria, QField } from "@/components/ui/quartz/QField";
import { maxBirthDate, MIN_BIRTH_DATE, type WhoData, type WhoErrors } from "./model";

interface WhoStepProps {
  value: WhoData;
  errors: WhoErrors;
  onChange: (next: WhoData) => void;
}

export function WhoStep({ value, errors, onChange }: WhoStepProps) {
  const max = useMemo(() => maxBirthDate(), []);
  const set = (patch: Partial<WhoData>) => onChange({ ...value, ...patch });
  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-2">
        <h1 data-step-heading tabIndex={-1} className="t-display outline-none">
          Come ti chiami?
        </h1>
        <p className="t-body text-ink-2">Ci serve per il tuo profilo.</p>
      </div>
      <div className="flex flex-col gap-4">
        <QField id="first-name" label="Nome" error={errors.firstName}>
          <input
            {...fieldAria("first-name", errors.firstName)}
            value={value.firstName}
            onChange={(e) => set({ firstName: e.target.value })}
            type="text"
            autoComplete="given-name"
            autoCapitalize="words"
            autoCorrect="off"
            enterKeyHint="next"
            maxLength={60}
            className="q-input"
          />
        </QField>
        <QField id="last-name" label="Cognome" error={errors.lastName}>
          <input
            {...fieldAria("last-name", errors.lastName)}
            value={value.lastName}
            onChange={(e) => set({ lastName: e.target.value })}
            type="text"
            autoComplete="family-name"
            autoCapitalize="words"
            autoCorrect="off"
            enterKeyHint="next"
            maxLength={60}
            className="q-input"
          />
        </QField>
        <QField id="birth-date" label="Data di nascita" error={errors.birthDate}>
          <input
            {...fieldAria("birth-date", errors.birthDate)}
            value={value.birthDate}
            onChange={(e) => set({ birthDate: e.target.value })}
            type="date"
            min={MIN_BIRTH_DATE}
            max={max}
            autoComplete="bday"
            enterKeyHint="done"
            suppressHydrationWarning
            className="q-input text-left"
          />
        </QField>
      </div>
    </div>
  );
}
