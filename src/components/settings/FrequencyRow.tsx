"use client";
import { useRouter } from "next/navigation";
import { useTransition } from "react";
import { RefreshIcon } from "@/components/ui/quartz/Icons";
import { QButton } from "@/components/ui/quartz/QButton";
import { useToast } from "@/components/ui/Toast";
import { resumeSuggestions } from "@/lib/actions/suggestions";
import type { DensityLevel } from "@/lib/ranking";

const STATE_TEXT: Record<DensityLevel, string> = {
  high: "Attivi: ne vedi parecchi.",
  normal: "Attivi: frequenza normale.",
  low: "Attivi, ma più rari: ne hai scartati diversi.",
  paused: "In pausa: ne hai scartati molti.",
};

/** Riga (non link) con lo stato dei suggerimenti e, se servono, il pulsante per riattivarli. */
export function FrequencyRow({ level }: { level: DensityLevel }) {
  const toast = useToast();
  const router = useRouter();
  const [pending, start] = useTransition();
  const canResume = level === "low" || level === "paused";
  return (
    <div className="flex flex-col gap-3 px-4 py-3">
      <div className="flex items-start gap-3">
        <span aria-hidden="true" className="mt-0.5 shrink-0 text-ink-2">
          <RefreshIcon className="size-5" />
        </span>
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <p className="text-base font-medium">Frequenza</p>
          <p className="t-caption">{STATE_TEXT[level]}</p>
        </div>
      </div>
      {canResume && (
        <QButton
          variant="secondary"
          disabled={pending}
          className="h-11 self-start"
          onClick={() =>
            start(async () => {
              await resumeSuggestions();
              toast("Suggerimenti riattivati");
              router.refresh();
            })
          }
        >
          Riattiva suggerimenti
        </QButton>
      )}
    </div>
  );
}
