import Link from "next/link";
import { ChevronLeftIcon } from "@/components/ui/quartz/Icons";

interface SettingsHeaderProps {
  title: string;
  subtitle?: string;
  backHref: string;
  backLabel: string;
}

/** Intestazione delle pagine impostazioni: link indietro da 44 px, titolo e sottotitolo. */
export function SettingsHeader({ title, subtitle, backHref, backLabel }: SettingsHeaderProps) {
  return (
    <header className="flex flex-col gap-3 pt-[max(0.5rem,env(safe-area-inset-top))] pb-6">
      <Link
        href={backHref}
        className="press q-focus -ml-3 inline-flex min-h-11 items-center gap-1 self-start rounded-full pr-4 pl-2 text-base font-medium text-ink"
      >
        <ChevronLeftIcon className="size-6" />
        {backLabel}
      </Link>
      <h1 className="t-display">{title}</h1>
      {subtitle && <p className="t-body text-ink-2">{subtitle}</p>}
    </header>
  );
}
