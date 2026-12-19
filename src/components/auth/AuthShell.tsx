import type { ReactNode } from "react";
import { OrbitMark } from "@/components/ui/quartz/Icons";

/** Pagina di accesso: a tutto schermo su telefono, scheda Quarzo da `sm` in su. Colonna da 420px. */
export function AuthShell({ children }: { children: ReactNode }) {
  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-[420px] flex-col px-5 pt-[max(1.25rem,env(safe-area-inset-top))] pb-[max(1.5rem,env(safe-area-inset-bottom))] sm:justify-center sm:px-0 sm:py-10">
      <div className="flex flex-1 flex-col gap-8 sm:flex-none sm:quartz-card sm:p-8">
        <div className="flex items-center gap-2 text-ink">
          <OrbitMark className="size-7" />
          <span className="font-display text-[20px] font-semibold leading-none tracking-[-0.01em]">Orbit</span>
        </div>
        {children}
      </div>
    </main>
  );
}
