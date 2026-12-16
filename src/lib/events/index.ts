import "server-only";
import { isMockMode } from "@/lib/env";
import { createFixtureProvider } from "./fixture";
import { createTicketmasterProvider } from "./ticketmaster";
import type { EventProvider } from "./types";

export type * from "./types";

export function getProvider(): EventProvider {
  if (isMockMode()) return createFixtureProvider();
  return createTicketmasterProvider(process.env.TICKETMASTER_API_KEY);
}
