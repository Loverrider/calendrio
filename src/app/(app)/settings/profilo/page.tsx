import { redirect } from "next/navigation";
import { ProfileForm } from "@/components/settings/ProfileForm";
import { SettingsHeader } from "@/components/settings/SettingsHeader";
import { requireRepo } from "@/lib/auth";

export const dynamic = "force-dynamic";

export default async function ProfilePage() {
  const profile = await (await requireRepo()).getProfile();
  if (!profile) redirect("/onboarding");
  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-xl flex-col">
      <div className="px-5">
        <SettingsHeader title="Profilo" subtitle="Nome, cognome e data di nascita." backHref="/settings" backLabel="Impostazioni" />
      </div>
      <ProfileForm
        initial={{ firstName: profile.firstName ?? profile.displayName ?? "", lastName: profile.lastName ?? "", birthDate: profile.birthDate ?? "" }}
      />
    </main>
  );
}
