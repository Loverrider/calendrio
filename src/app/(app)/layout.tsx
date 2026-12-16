import { redirect } from "next/navigation";
import { getRepo } from "@/lib/data";

export default async function AppLayout({ children }: { children: React.ReactNode }) {
  const profile = await (await getRepo()).getProfile();
  if (!profile?.onboardedAt) redirect("/onboarding");
  return <>{children}</>;
}
