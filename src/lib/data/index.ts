import "server-only";
import { isMockMode } from "@/lib/env";
import type { Repo } from "./types";

export type * from "./types";

export async function getRepo(): Promise<Repo> {
  if (isMockMode()) {
    const { createMemoryRepo } = await import("./memory-repo");
    return createMemoryRepo();
  }
  const [{ createClient }, { createSupabaseRepo }] = await Promise.all([
    import("@/lib/supabase/server"),
    import("./supabase-repo"),
  ]);
  return createSupabaseRepo(await createClient());
}
