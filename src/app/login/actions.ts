"use server";

import { cookies, headers } from "next/headers";
import { redirect } from "next/navigation";
import { z } from "zod";
import { isMockMode } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";

export interface AuthState {
  error?: string;
  message?: string;
  fieldErrors?: { email?: string; password?: string };
}

const MSG = {
  email: "Inserisci un indirizzo email valido.",
  passwordRequired: "Inserisci la password.",
  passwordShort: "Almeno 8 caratteri.",
  passwordLong: "Al massimo 72 caratteri.",
  wrongCredentials: "Email o password non corretti.",
  notConfirmed: "Conferma prima l'indirizzo email dal link che ti abbiamo mandato.",
  checkMail: "Controlla la posta: ti abbiamo mandato un link per confermare l'indirizzo. Poi torna qui e accedi.",
  resetSent: "Se l'indirizzo è registrato, riceverai un link per scegliere una nuova password.",
  exists: "Esiste già un account con questo indirizzo: prova ad accedere.",
  weak: "La password è troppo debole: scegline una più lunga o meno comune.",
  linkExpired: "Il link è scaduto. Richiedi un nuovo link dalla pagina di accesso.",
  generic: "Qualcosa è andato storto. Riprova.",
} as const;

const emailSchema = z.string().trim().toLowerCase().pipe(z.email({ error: MSG.email }));

async function origin() {
  const h = await headers();
  const host = h.get("x-forwarded-host") ?? h.get("host");
  const proto = h.get("x-forwarded-proto") ?? (host?.startsWith("localhost") ? "http" : "https");
  return `${proto}://${host}`;
}

/** Modalità demo: nessun account reale, basta il cookie che il proxy riconosce. */
async function enterDemo(): Promise<never> {
  (await cookies()).set("orbit_demo", "1", { path: "/", httpOnly: true, sameSite: "lax" });
  redirect("/");
}

function mapAuthError(error: { code?: string; message?: string }): string {
  switch (error.code) {
    case "invalid_credentials":
      return MSG.wrongCredentials;
    case "email_not_confirmed":
      return MSG.notConfirmed;
    case "user_already_exists":
    case "email_exists":
      return MSG.exists;
    case "weak_password":
      return MSG.weak;
    default:
      return error.message === "Invalid login credentials" ? MSG.wrongCredentials : MSG.generic;
  }
}

function readCredentials(formData: FormData, mode: "signin" | "signup") {
  const rawEmail = String(formData.get("email") ?? "");
  const password = String(formData.get("password") ?? "");
  const email = emailSchema.safeParse(rawEmail);
  const fieldErrors: NonNullable<AuthState["fieldErrors"]> = {};
  if (!email.success) fieldErrors.email = MSG.email;
  if (mode === "signin") {
    if (!password) fieldErrors.password = MSG.passwordRequired;
  } else if (password.length < 8) fieldErrors.password = MSG.passwordShort;
  else if (password.length > 72) fieldErrors.password = MSG.passwordLong;

  if (!email.success || Object.keys(fieldErrors).length > 0) {
    return { ok: false as const, state: { fieldErrors } satisfies AuthState };
  }
  return { ok: true as const, email: email.data, password };
}

export async function signInWithPassword(_prev: AuthState, formData: FormData): Promise<AuthState> {
  if (isMockMode()) return enterDemo();
  const creds = readCredentials(formData, "signin");
  if (!creds.ok) return creds.state;
  const supabase = await createClient();
  const { error } = await supabase.auth.signInWithPassword({ email: creds.email, password: creds.password });
  if (error) return { error: mapAuthError(error) };
  redirect("/");
}

export async function signUpWithPassword(_prev: AuthState, formData: FormData): Promise<AuthState> {
  if (isMockMode()) return enterDemo();
  const creds = readCredentials(formData, "signup");
  if (!creds.ok) return creds.state;
  const supabase = await createClient();
  const { data, error } = await supabase.auth.signUp({
    email: creds.email,
    password: creds.password,
    options: { emailRedirectTo: `${await origin()}/auth/confirm` },
  });
  if (error) return { error: mapAuthError(error) };
  if (data.session) redirect("/");
  return { message: MSG.checkMail };
}

export async function requestPasswordReset(_prev: AuthState, formData: FormData): Promise<AuthState> {
  if (isMockMode()) return { message: MSG.resetSent };
  const rawEmail = String(formData.get("email") ?? "");
  const email = emailSchema.safeParse(rawEmail);
  if (!email.success) return { fieldErrors: { email: MSG.email } };
  const supabase = await createClient();
  const { error } = await supabase.auth.resetPasswordForEmail(email.data, {
    redirectTo: `${await origin()}/auth/confirm?next=/auth/update-password`,
  });
  // Stessa risposta se l'indirizzo esiste o no: non riveliamo chi ha un account.
  if (error && error.code !== "user_not_found") return { error: MSG.generic };
  return { message: MSG.resetSent };
}

export async function updatePassword(_prev: AuthState, formData: FormData): Promise<AuthState> {
  if (isMockMode()) return enterDemo();
  const password = String(formData.get("password") ?? "");
  if (password.length < 8) return { fieldErrors: { password: MSG.passwordShort } };
  if (password.length > 72) return { fieldErrors: { password: MSG.passwordLong } };
  const supabase = await createClient();
  const { data } = await supabase.auth.getUser();
  if (!data.user) return { error: MSG.linkExpired };
  const { error } = await supabase.auth.updateUser({ password });
  if (error) return { error: mapAuthError(error) };
  redirect("/");
}

export async function signInWithGoogle(): Promise<void> {
  if (isMockMode()) return enterDemo();
  const supabase = await createClient();
  const { data, error } = await supabase.auth.signInWithOAuth({
    provider: "google",
    options: { redirectTo: `${await origin()}/auth/callback` },
  });
  if (error || !data.url) redirect("/login?error=oauth");
  redirect(data.url);
}
