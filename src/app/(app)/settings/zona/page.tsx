import { redirect } from "next/navigation";
import { SettingsHeader } from "@/components/settings/SettingsHeader";
import { ZoneForm } from "@/components/settings/ZoneForm";
import { requireRepo } from "@/lib/auth";

export const dynamic = "force-dynamic";

export default async function ZonePage() {
  const profile = await (await requireRepo()).getProfile();
  if (!profile) redirect("/onboarding");
  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-xl flex-col">
      <div className="px-5">
        <SettingsHeader title="Zona e raggio" subtitle="Da dove parti e fin dove ti spingi." backHref="/settings" backLabel="Impostazioni" />
      </div>
      <ZoneForm profile={profile} />
    </main>
  );
}
