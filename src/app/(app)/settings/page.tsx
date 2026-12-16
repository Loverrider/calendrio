import Link from "next/link";
import { redirect } from "next/navigation";
import { SettingsForm } from "@/components/settings/SettingsForm";
import { requireRepo } from "@/lib/auth";
import { computeDensity } from "@/lib/ranking";

export const dynamic = "force-dynamic";

export default async function SettingsPage() {
  const repo = await requireRepo();
  const [profile, feedback] = await Promise.all([repo.getProfile(), repo.listFeedback(50)]);
  if (!profile) redirect("/onboarding");
  const { level } = computeDensity(feedback, new Date());
  return (
    <main className="mx-auto flex w-full max-w-2xl flex-col gap-6 px-4 pb-16 pt-[max(1.5rem,env(safe-area-inset-top))]">
      <Link href="/" className="focus-ring flex min-h-11 items-center gap-2 self-start text-sm text-white/60 hover:text-ink">
        <span aria-hidden="true">‹</span> Calendario
      </Link>
      <h1 className="text-4xl font-light tracking-tight">Impostazioni</h1>
      <SettingsForm profile={profile} level={level} />
    </main>
  );
}
