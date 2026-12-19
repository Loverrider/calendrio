import Link from "next/link";
import type { ReactNode } from "react";
import { ChevronRightIcon } from "@/components/ui/quartz/Icons";

interface SettingsRowProps {
  href: string;
  icon: ReactNode;
  label: string;
  /** Valore attuale, a destra (troncato se lungo). */
  value?: string;
}

/** Riga stile iPhone: icona, etichetta, valore e freccia. Porta a una pagina dedicata. */
export function SettingsRow({ href, icon, label, value }: SettingsRowProps) {
  return (
    <Link
      href={href}
      className="press q-focus q-hover-line flex min-h-14 items-center gap-3 px-4 py-2 focus-visible:outline-offset-[-2px]"
    >
      <span aria-hidden="true" className="shrink-0 text-ink-2">
        {icon}
      </span>
      <span className="shrink-0 text-base font-medium">{label}</span>
      <span className="t-caption ml-auto min-w-0 flex-1 truncate text-right">{value}</span>
      <ChevronRightIcon className="size-5 shrink-0 text-ink-3" />
    </Link>
  );
}
