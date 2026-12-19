import type { ReactNode } from "react";

/** Gruppo di righe: titolo sopra, scheda con righe separate sotto. */
export function SettingsGroup({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-2">
      <h2 className="t-label px-1">{title}</h2>
      <div className="quartz-card divide-y divide-line overflow-hidden rounded-[20px]">{children}</div>
    </section>
  );
}
