import "server-only";
import type { z } from "zod";

export const USER_AGENT = "Orbit-calendar/0.1";
const TIMEOUT_MS = 2500;
const REVALIDATE_S = 86_400;

/** GET JSON con timeout, cache e validazione zod. Non lancia mai: risposta non valida, non JSON o errore -> null. */
export async function getJson<T extends z.ZodType>(
  url: string,
  schema: T,
  fetchImpl: typeof fetch,
): Promise<z.output<T> | null> {
  try {
    const res = await fetchImpl(url, {
      headers: { "User-Agent": USER_AGENT, Accept: "application/json" },
      signal: AbortSignal.timeout(TIMEOUT_MS),
      next: { revalidate: REVALIDATE_S },
    } as RequestInit);
    if (!res.ok) return null;
    const parsed = schema.safeParse(JSON.parse(await res.text()));
    return parsed.success ? parsed.data : null;
  } catch {
    return null;
  }
}
