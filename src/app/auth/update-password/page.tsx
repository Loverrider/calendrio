import { redirect } from "next/navigation";
import { AuthShell } from "@/components/auth/AuthShell";
import { UpdatePasswordForm } from "@/components/auth/UpdatePasswordForm";
import { isMockMode } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";

export default async function UpdatePasswordPage() {
  const mock = isMockMode();
  if (!mock) {
    const supabase = await createClient();
    const { data } = await supabase.auth.getUser();
    if (!data.user) redirect("/login?error=auth");
  }
  return (
    <AuthShell>
      <UpdatePasswordForm mock={mock} />
    </AuthShell>
  );
}
