"use client";
import { useActionState, useState } from "react";
import { requestPasswordReset, signInWithGoogle, signInWithPassword, signUpWithPassword, type AuthState } from "@/app/login/actions";
import { GoogleIcon } from "@/components/ui/quartz/Icons";
import { QButton } from "@/components/ui/quartz/QButton";
import { fieldAria, QField } from "@/components/ui/quartz/QField";
import { PasswordField } from "./PasswordField";

type Mode = "signin" | "signup" | "reset";

interface AuthFormProps {
  mock: boolean;
  /** Codice errore arrivato dall'URL (es. link scaduto). */
  urlError?: string;
}

const MODES: { value: Exclude<Mode, "reset">; label: string }[] = [
  { value: "signin", label: "Accedi" },
  { value: "signup", label: "Crea account" },
];

export function AuthForm({ mock, urlError }: AuthFormProps) {
  const [mode, setMode] = useState<Mode>("signin");
  const [email, setEmail] = useState("");
  const [signIn, signInAction, signInPending] = useActionState<AuthState, FormData>(signInWithPassword, {});
  const [signUp, signUpAction, signUpPending] = useActionState<AuthState, FormData>(signUpWithPassword, {});
  const [reset, resetAction, resetPending] = useActionState<AuthState, FormData>(requestPasswordReset, {});

  const state = mode === "signin" ? signIn : mode === "signup" ? signUp : reset;
  const pending = mode === "signin" ? signInPending : mode === "signup" ? signUpPending : resetPending;
  const action = mode === "signin" ? signInAction : mode === "signup" ? signUpAction : resetAction;
  const urlMessage = urlError ? (urlError === "auth" ? "Accesso non riuscito. Il link potrebbe essere scaduto: riprova." : "Qualcosa è andato storto. Riprova.") : null;
  const error = state.error ?? (state === signIn && !state.fieldErrors ? urlMessage : null);

  return (
    <div className="flex flex-col gap-8">
      <div className="flex flex-col gap-3">
        <h1 className="t-display">Gli eventi che ti somigliano, nel tuo calendario.</h1>
        <p className="t-body text-ink-2">Concerti, mostre e partite vicino a te, scelti in base a quello che ami.</p>
      </div>

      {mode !== "reset" && (
        <div role="radiogroup" aria-label="Accesso o registrazione" className="grid grid-cols-2 gap-1 rounded-2xl bg-ink/[0.06] p-1">
          {MODES.map((m) => (
            <label
              key={m.value}
              className="press flex min-h-11 cursor-pointer items-center justify-center rounded-xl text-[15px] font-semibold text-ink-2 has-[:checked]:bg-white has-[:checked]:text-ink has-[:checked]:shadow-[0_1px_2px_rgb(29_27_25/0.12)] has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-ink"
            >
              <input type="radio" name="mode" value={m.value} checked={mode === m.value} onChange={() => setMode(m.value)} className="sr-only" />
              {m.label}
            </label>
          ))}
        </div>
      )}

      <form key={mode} action={action} noValidate className="flex flex-col gap-4">
        <QField id="email" label="Email" error={state.fieldErrors?.email}>
          <input
            {...fieldAria("email", state.fieldErrors?.email)}
            name="email"
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            autoComplete="email"
            autoCapitalize="none"
            autoCorrect="off"
            spellCheck={false}
            inputMode="email"
            enterKeyHint={mode === "reset" ? "send" : "next"}
            className="q-input"
          />
        </QField>
        {mode !== "reset" && (
          <PasswordField
            id="password"
            autoComplete={mode === "signup" ? "new-password" : "current-password"}
            hint={mode === "signup" ? "Almeno 8 caratteri" : undefined}
            error={state.fieldErrors?.password}
          />
        )}

        {error && (
          <p role="alert" className="t-caption text-danger">
            {error}
          </p>
        )}
        {state.message && (
          <p role="status" className="t-body rounded-2xl bg-white/80 p-4 text-ink shadow-[0_0_0_1px_rgb(29_27_25/0.06)]">
            {state.message}
          </p>
        )}

        <QButton type="submit" disabled={pending} className="w-full">
          {pending ? "Un attimo…" : mode === "signin" ? "Accedi" : mode === "signup" ? "Crea account" : "Invia link di reset"}
        </QButton>

        {mode === "signin" && (
          <QButton variant="ghost" onClick={() => setMode("reset")} className="self-center">
            Password dimenticata?
          </QButton>
        )}
        {mode === "reset" && (
          <QButton variant="ghost" onClick={() => setMode("signin")} className="self-center">
            Torna all&apos;accesso
          </QButton>
        )}
      </form>

      {mode !== "reset" && (
        <div className="flex flex-col gap-4">
          <div className="t-caption flex items-center gap-3" aria-hidden="true">
            <span className="h-px flex-1 bg-line" />
            oppure
            <span className="h-px flex-1 bg-line" />
          </div>
          <form action={signInWithGoogle}>
            <QButton type="submit" variant="secondary" className="w-full">
              <GoogleIcon />
              Continua con Google
            </QButton>
          </form>
        </div>
      )}

      {mock && <p className="t-caption text-center">Modalità demo: nessun account reale.</p>}
    </div>
  );
}
