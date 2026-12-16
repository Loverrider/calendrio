import { redirect } from "next/navigation";
import { ToastProvider } from "@/components/ui/Toast";
import { getRepo } from "@/lib/data";

export default async function AppLayout({ children }: { children: React.ReactNode }) {
  const profile = await (await getRepo()).getProfile();
  if (!profile?.onboardedAt) redirect("/onboarding");
  return <ToastProvider>{children}</ToastProvider>;
}
