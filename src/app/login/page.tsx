import { GlassPanel } from "@/components/ui/GlassPanel";
import { Button } from "@/components/ui/Button";
import { inputClass } from "@/components/ui/Field";
import { isMockMode } from "@/lib/env";
import { signInWithGoogle, signInWithOtp } from "./actions";

export default async function LoginPage({ searchParams }: { searchParams: Promise<{ sent?: string; error?: string }> }) {
  const sp = await searchParams;
  const mock = isMockMode();
  return (
    <main className="flex min-h-dvh items-center justify-center px-4 py-8">
      <GlassPanel className="flex w-full max-w-sm flex-col gap-8 p-8">
        <div className="text-center">
          <div className="mx-auto mb-5 flex size-14 items-center justify-center" aria-hidden="true">
            <svg viewBox="0 0 56 56" className="size-14">
              <ellipse cx="28" cy="28" rx="24" ry="9" fill="none" stroke="rgba(168,216,255,0.5)" transform="rotate(-25 28 28)" />
              <circle cx="28" cy="28" r="6" fill="#a8d8ff" />
            </svg>
          </div>
          <h1 className="text-4xl font-light tracking-tight">Orbit</h1>
          <p className="mt-2 text-sm text-white/55">Il tuo tempo, in orbita.</p>
        </div>

        {sp.error && (
          <p role="alert" className="rounded-2xl border border-rose-300/20 bg-rose-400/10 px-4 py-3 text-sm text-rose-200">
            {sp.error === "auth" ? "Accesso non riuscito. Il link potrebbe essere scaduto: riprova." : "Qualcosa è andato storto. Riprova."}
          </p>
        )}

        {mock ? (
          <form action="/auth/demo" method="post">
            <Button type="submit" variant="primary" className="w-full">
              Entra in modalità demo
            </Button>
          </form>
        ) : sp.sent ? (
          <div role="status" className="rounded-2xl border border-accent/25 bg-accent/10 px-4 py-4 text-center">
            <p className="font-medium">Controlla la tua email</p>
            <p className="mt-1 text-sm text-white/60">Ti abbiamo inviato un link per accedere.</p>
          </div>
        ) : (
          <div className="flex flex-col gap-4">
            <form action={signInWithOtp} className="flex flex-col gap-3">
              <label htmlFor="email" className="label-caps">
                Email
              </label>
              <input id="email" name="email" type="email" required autoComplete="email" placeholder="la-tua@email.it" className={inputClass} />
              <Button type="submit" variant="primary">
                Inviami il link
              </Button>
            </form>
            <p className="text-center text-xs text-white/40">oppure</p>
            <form action={signInWithGoogle}>
              <Button type="submit" className="w-full">
                Continua con Google
              </Button>
            </form>
          </div>
        )}
      </GlassPanel>
    </main>
  );
}
