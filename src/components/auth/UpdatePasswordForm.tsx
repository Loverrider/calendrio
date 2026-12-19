"use client";
import { useActionState } from "react";
import { updatePassword, type AuthState } from "@/app/login/actions";
import { QButton } from "@/components/ui/quartz/QButton";
import { PasswordField } from "./PasswordField";

export function UpdatePasswordForm({ mock }: { mock: boolean }) {
  const [state, action, pending] = useActionState<AuthState, FormData>(updatePassword, {});
  return (
    <div className="flex flex-col gap-8">
      <h1 className="t-display">Scegli una nuova password</h1>
      <form action={action} noValidate className="flex flex-col gap-4">
        <PasswordField id="new-password" label="Nuova password" autoComplete="new-password" hint="Almeno 8 caratteri" error={state.fieldErrors?.password} />
        {state.error && (
          <p role="alert" className="t-caption text-danger">
            {state.error}
          </p>
        )}
        <QButton type="submit" disabled={pending} className="w-full">
          {pending ? "Un attimo…" : "Salva password"}
        </QButton>
        {mock && <p className="t-caption text-center">Modalità demo: nessun account reale.</p>}
      </form>
    </div>
  );
}
