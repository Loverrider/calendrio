import { QButton } from "@/components/ui/quartz/QButton";

interface SaveBarProps {
  pending: boolean;
  disabled?: boolean;
  error?: string | null;
}

/** Barra in basso con "Salva". Va dentro un <form>: il pulsante invia il modulo. */
export function SaveBar({ pending, disabled, error }: SaveBarProps) {
  return (
    <div className="sticky bottom-0 z-30 flex flex-col gap-2 bg-quartz-100/90 px-5 pt-3 pb-[max(1rem,env(safe-area-inset-bottom))] backdrop-blur-xl">
      {error && (
        <p role="alert" className="t-caption text-danger">
          {error}
        </p>
      )}
      <QButton type="submit" disabled={pending || disabled} className="w-full">
        {pending ? "Salvo…" : "Salva"}
      </QButton>
    </div>
  );
}
