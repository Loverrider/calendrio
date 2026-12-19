import Link from "next/link";
import { redirect } from "next/navigation";
import { isFollowCategory } from "@/components/onboarding/model";
import { FollowsManager } from "@/components/settings/FollowsManager";
import { SettingsHeader } from "@/components/settings/SettingsHeader";
import { requireRepo } from "@/lib/auth";
import { FOLLOW_CATEGORIES } from "@/lib/contracts";

export const dynamic = "force-dynamic";

export default async function FollowsPage() {
  const repo = await requireRepo();
  const [profile, follows] = await Promise.all([repo.getProfile(), repo.listFollows()]);
  if (!profile) redirect("/onboarding");
  const categories = FOLLOW_CATEGORIES.filter(
    (c) => isFollowCategory(c) && (profile.interests.includes(c) || follows.some((f) => f.category === c)),
  );
  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-xl flex-col px-5 pb-16">
      <SettingsHeader title="Chi segui" subtitle="Le modifiche si salvano subito." backHref="/settings" backLabel="Impostazioni" />
      {categories.length > 0 ? (
        <FollowsManager initial={follows} categories={categories} />
      ) : (
        <div className="flex flex-col items-start gap-3">
          <p className="t-body text-ink-2">Per seguire artisti o squadre scegli prima almeno una categoria tra i tuoi interessi.</p>
          <Link href="/settings/interessi" className="press q-focus inline-flex min-h-11 items-center rounded-2xl border border-line bg-white px-5 font-semibold">
            Scegli i tuoi interessi
          </Link>
        </div>
      )}
    </main>
  );
}
