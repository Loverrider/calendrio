import { redirect } from "next/navigation";
import { Wizard } from "@/components/onboarding/Wizard";
import { requireRepo, UnauthorizedError } from "@/lib/auth";
import { isMockMode } from "@/lib/env";

/** Nome e cognome dai metadati Google, se presenti (mai in modalità demo). */
async function googleNames(): Promise<{ firstName: string; lastName: string }> {
  if (isMockMode()) return { firstName: "", lastName: "" };
  try {
    const { createClient } = await import("@/lib/supabase/server");
    const supabase = await createClient();
    const { data } = await supabase.auth.getUser();
    const meta = (data.user?.user_metadata ?? {}) as Record<string, unknown>;
    const str = (v: unknown) => (typeof v === "string" ? v.trim() : "");
    let firstName = str(meta.given_name);
    let lastName = str(meta.family_name);
    if (!firstName && !lastName) {
      const [first = "", ...rest] = str(meta.full_name || meta.name).split(/\s+/);
      firstName = first;
      lastName = rest.join(" ");
    }
    return { firstName, lastName };
  } catch {
    return { firstName: "", lastName: "" };
  }
}

export default async function OnboardingPage() {
  let profile;
  try {
    profile = await (await requireRepo()).getProfile();
  } catch (e) {
    if (e instanceof UnauthorizedError) redirect("/login");
    throw e;
  }
  if (profile?.onboardedAt) redirect("/");
  const { firstName, lastName } = await googleNames();
  return <Wizard initialFirstName={firstName} initialLastName={lastName} />;
}
