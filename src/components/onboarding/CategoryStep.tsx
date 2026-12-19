"use client";
import { CheckIcon } from "@/components/ui/quartz/Icons";
import { TOPICS } from "@/lib/topics";
import { CATEGORY_EXAMPLES } from "./model";

interface CategoryStepProps {
  value: string[];
  error: string | null;
  onToggle: (key: string) => void;
  /** Titolo e sottotitolo del passo (da nascondere dove la pagina ha già il suo titolo, es. impostazioni). */
  intro?: boolean;
}

export function CategoryStep({ value, error, onToggle, intro = true }: CategoryStepProps) {
  return (
    <div className="flex flex-col gap-6">
      {intro && (
        <div className="flex flex-col gap-2">
          <h1 data-step-heading tabIndex={-1} className="t-display outline-none">
            Cosa ti piace?
          </h1>
          <p className="t-body text-ink-2">Scegli una o più categorie: il resto lo affiniamo dopo.</p>
        </div>
      )}
      <ul className="quartz-card divide-y divide-line overflow-hidden" aria-label="Categorie">
        {TOPICS.map((t) => {
          const on = value.includes(t.key);
          return (
            <li key={t.key}>
              <button
                type="button"
                aria-pressed={on}
                onClick={() => onToggle(t.key)}
                className="q-focus flex min-h-[72px] w-full touch-manipulation select-none items-center justify-between gap-4 px-5 py-4 text-left transition-colors duration-150 active:bg-ink/[0.06] focus-visible:outline-offset-[-2px]"
              >
                <span className="flex min-w-0 flex-col gap-0.5">
                  <span className="font-display text-xl leading-7 font-semibold tracking-[-0.01em]">{t.label}</span>
                  <span className="t-caption">{CATEGORY_EXAMPLES[t.key]}</span>
                </span>
                <span
                  aria-hidden="true"
                  className={`flex size-6 shrink-0 items-center justify-center rounded-lg border transition-colors duration-150 ${
                    on ? "border-ink bg-ink text-quartz-50" : "border-ink/25 bg-white/60 text-transparent"
                  }`}
                >
                  <CheckIcon className="size-4" />
                </span>
              </button>
            </li>
          );
        })}
      </ul>
      {error && (
        <p role="alert" className="t-caption -mt-3 text-danger">
          {error}
        </p>
      )}
    </div>
  );
}
