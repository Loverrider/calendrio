import { redirect } from "next/navigation";
import { InterestsForm } from "@/components/settings/InterestsForm";
import { SettingsHeader } from "@/components/settings/SettingsHeader";
import { requireRepo } from "@/lib/auth";

export const dynamic = "force-dynamic";

export default async function InterestsPage() {
  const profile = await (await requireRepo()).getProfile();
  if (!profile) redirect("/onboarding");
  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-xl flex-col">
      <div className="px-5">
        <SettingsHeader title="Interessi" backHref="/settings" backLabel="Impostazioni" />
      </div>
      <InterestsForm profile={profile} />
    </main>
  );
}
