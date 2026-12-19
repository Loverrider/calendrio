import { format, parseISO } from "date-fns";
import { it } from "date-fns/locale";
import Link from "next/link";
import { redirect } from "next/navigation";
import { FrequencyRow } from "@/components/settings/FrequencyRow";
import { SettingsGroup } from "@/components/settings/SettingsGroup";
import { SettingsHeader } from "@/components/settings/SettingsHeader";
import { SettingsRow } from "@/components/settings/SettingsRow";
import { Avatar } from "@/components/ui/quartz/Avatar";
import { ChevronRightIcon, LogoutIcon, PinIcon, StarIcon, TagIcon } from "@/components/ui/quartz/Icons";
import { requireRepo } from "@/lib/auth";
import { computeDensity } from "@/lib/ranking";
import { TOPICS } from "@/lib/topics";

export const dynamic = "force-dynamic";

export default async function SettingsPage() {
  const repo = await requireRepo();
  const [profile, feedback, follows] = await Promise.all([repo.getProfile(), repo.listFeedback(50), repo.listFollows()]);
  if (!profile) redirect("/onboarding");
  const { level } = computeDensity(feedback, new Date());

  const first = profile.firstName ?? profile.displayName ?? "";
  const fullName = [first, profile.lastName].filter(Boolean).join(" ") || "Il tuo profilo";
  const birth = profile.birthDate ? format(parseISO(profile.birthDate), "d MMMM yyyy", { locale: it }) : "Aggiungi la data di nascita";
  const interestLabels = TOPICS.filter((t) => profile.interests.includes(t.key)).map((t) => t.label).join(", ");
  const followsLabel = follows.length === 0 ? "Nessuno" : follows.length === 1 ? "1 nome" : `${follows.length} nomi`;
  const zone = [profile.homeLabel, `${profile.radiusKm} km`].filter(Boolean).join(" · ");

  return (
    <main className="mx-auto flex w-full max-w-xl flex-col gap-6 px-5 pb-16">
      <SettingsHeader title="Impostazioni" backHref="/" backLabel="Calendario" />

      <Link
        href="/settings/profilo"
        className="quartz-card press q-focus q-hover-line flex min-h-[88px] items-center gap-4 rounded-[20px] p-4"
      >
        <Avatar name={fullName} imageUrl={null} kind="artist" size={48} />
        <span className="flex min-w-0 flex-1 flex-col gap-0.5">
          <span className="t-title truncate">{fullName}</span>
          <span className="t-caption truncate">{birth}</span>
        </span>
        <ChevronRightIcon className="size-5 shrink-0 text-ink-3" />
      </Link>

      <SettingsGroup title="Cosa ti proponiamo">
        <SettingsRow href="/settings/interessi" icon={<TagIcon />} label="Interessi" value={interestLabels} />
        <SettingsRow href="/settings/seguiti" icon={<StarIcon />} label="Chi segui" value={followsLabel} />
        <SettingsRow href="/settings/zona" icon={<PinIcon />} label="Zona e raggio" value={zone} />
      </SettingsGroup>

      <SettingsGroup title="Suggerimenti nel calendario">
        <FrequencyRow level={level} />
      </SettingsGroup>

      <SettingsGroup title="Account">
        <form action="/auth/signout" method="post">
          <button
            type="submit"
            className="press q-focus q-hover-line flex min-h-14 w-full items-center gap-3 px-4 py-2 text-left text-base font-medium text-danger focus-visible:outline-offset-[-2px]"
          >
            <LogoutIcon className="size-5 shrink-0" />
            Esci
          </button>
        </form>
      </SettingsGroup>
    </main>
  );
}
