import type { ReactNode } from "react";

/** Etichetta + contenuto (slider, input...). */
export function Field({ label, htmlFor, children, hint }: { label: string; htmlFor?: string; children: ReactNode; hint?: ReactNode }) {
  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-baseline justify-between gap-3">
        <label htmlFor={htmlFor} className="label-caps">
          {label}
        </label>
        {hint}
      </div>
      {children}
    </div>
  );
}

export const inputClass =
  "focus-ring min-h-11 w-full rounded-2xl border border-white/10 bg-white/[0.04] px-4 text-sm text-ink placeholder:text-white/30";
