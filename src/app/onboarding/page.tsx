import { redirect } from "next/navigation";
import { Wizard } from "@/components/onboarding/Wizard";
import { requireRepo, UnauthorizedError } from "@/lib/auth";

export default async function OnboardingPage() {
  let profile;
  try {
    profile = await (await requireRepo()).getProfile();
  } catch (e) {
    if (e instanceof UnauthorizedError) redirect("/login");
    throw e;
  }
  if (profile?.onboardedAt) redirect("/");
  return (
    <main className="flex min-h-dvh items-center justify-center px-4 py-8">
      <Wizard />
    </main>
  );
}
