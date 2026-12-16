import { isMockMode } from "@/lib/env";
import { signInWithGoogle, signInWithOtp } from "./actions";

export default async function LoginPage({ searchParams }: { searchParams: Promise<{ sent?: string; error?: string }> }) {
  const sp = await searchParams;
  const btn = "w-full rounded-full border border-white/20 px-4 py-3 text-sm hover:bg-white/10";
  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-sm flex-col justify-center gap-6 p-6">
      <h1 className="text-3xl font-light tracking-widest">ORBIT</h1>
      {sp.sent && <p className="text-sm text-emerald-300">Controlla la tua email: ti abbiamo inviato il link di accesso.</p>}
      {sp.error && <p className="text-sm text-red-300">Accesso non riuscito. Riprova.</p>}
      {isMockMode() ? (
        <form action="/auth/demo" method="post">
          <button className={btn}>Entra in modalità demo</button>
        </form>
      ) : (
        <>
          <form action={signInWithOtp} className="flex flex-col gap-3">
            <input
              name="email"
              type="email"
              required
              placeholder="la-tua@email.it"
              className="rounded-full border border-white/20 bg-transparent px-4 py-3 text-sm"
            />
            <button className={btn}>Inviami il link magico</button>
          </form>
          <form action={signInWithGoogle}>
            <button className={btn}>Continua con Google</button>
          </form>
        </>
      )}
    </main>
  );
}
