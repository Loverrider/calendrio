import type { ReactNode } from "react";

interface QFieldProps {
  id: string;
  label: string;
  hint?: string;
  error?: string | null;
  /** Elemento interattivo; riceve id, aria-invalid e aria-describedby da chi lo costruisce. */
  children: ReactNode;
}

/** Etichetta sopra, controllo, poi suggerimento o errore (sempre in testo, non solo colore). */
export function QField({ id, label, hint, error, children }: QFieldProps) {
  return (
    <div className="flex flex-col gap-2">
      <label htmlFor={id} className="t-label">
        {label}
      </label>
      {children}
      {error ? (
        <p id={`${id}-msg`} role="alert" className="t-caption text-danger">
          {error}
        </p>
      ) : hint ? (
        <p id={`${id}-msg`} className="t-caption">
          {hint}
        </p>
      ) : null}
    </div>
  );
}

/** Attributi ARIA da applicare all'input di un QField. */
export function fieldAria(id: string, error?: string | null, hint?: string) {
  return { id, "aria-invalid": error ? true : undefined, "aria-describedby": error || hint ? `${id}-msg` : undefined } as const;
}
