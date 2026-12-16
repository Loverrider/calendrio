import type { Density, Suggestion } from "@/lib/ranking";

export type EventSource = "ticketmaster" | "fixture";

export interface ExternalEvent {
  id: string;
  source: EventSource;
  title: string;
  /** ISO con offset/Z; se il provider dà solo la data: quel giorno 00:00 Europe/Rome con allDay true */
  startsAt: string;
  allDay: boolean;
  /** 'YYYY-MM-DD' in Europe/Rome */
  localDate: string;
  venueName: string | null;
  city: string | null;
  lat: number;
  lng: number;
  url: string | null;
  imageUrl: string | null;
  topicKeys: string[];
  priceMin: number | null;
  currency: string | null;
}

export interface EventQuery {
  lat: number;
  lng: number;
  radiusKm: number;
  from: Date;
  to: Date;
  topicKeys: string[];
}

export interface ProviderResult {
  events: ExternalEvent[];
  warning?: "missing_api_key" | "rate_limited" | "provider_error";
}

export interface EventProvider {
  name: EventSource;
  search(q: EventQuery): Promise<ProviderResult>;
}

export interface SuggestionsResponse {
  days: Record<string, Suggestion[]>;
  density: Density;
  warning?: ProviderResult["warning"];
}
