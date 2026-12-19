import { redirect } from "next/navigation";
import { ArtistAlertSheet } from "@/components/alerts/ArtistAlertSheet";
import { ToastProvider } from "@/components/ui/Toast";
import { getRepo } from "@/lib/data";

export default async function AppLayout({ children }: { children: React.ReactNode }) {
  const profile = await (await getRepo()).getProfile();
  if (!profile?.onboardedAt) redirect("/onboarding");
  return (
    <>
      <div className="flex flex-1 flex-col">
        <ToastProvider>{children}</ToastProvider>
      </div>
      <ArtistAlertSheet />
    </>
  );
}
