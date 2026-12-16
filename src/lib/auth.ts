import "server-only";
import { isMockMode } from "@/lib/env";
import { getRepo } from "@/lib/data";
import type { Repo } from "@/lib/data/types";

export class UnauthorizedError extends Error {
  constructor() {
    super("unauthorized");
  }
}

/** Ritorna il repo dell'utente corrente; lancia UnauthorizedError se non autenticato (in mock: sempre demo). */
export async function requireRepo(): Promise<Repo> {
  if (!isMockMode()) {
    const { createClient } = await import("@/lib/supabase/server");
    const supabase = await createClient();
    const { data } = await supabase.auth.getUser();
    if (!data.user) throw new UnauthorizedError();
  }
  return getRepo();
}
