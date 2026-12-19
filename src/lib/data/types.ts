import type { Follow, FollowInput, OnboardingPayload } from "@/lib/contracts";

export interface Profile {
  id: string;
  displayName: string | null;
  firstName: string | null;
  lastName: string | null;
  /** 'YYYY-MM-DD' */
  birthDate: string | null;
  homeLat: number | null;
  homeLng: number | null;
  homeLabel: string | null;
  radiusKm: number;
  onboardedAt: string | null;
  interests: string[];
}

export interface PersonalEvent {
  id: string;
  title: string;
  notes: string | null;
  startsAt: string;
  endsAt: string;
  allDay: boolean;
  location: string | null;
  color: string | null;
  source: string | null;
  sourceExternalId: string | null;
}
export type PersonalEventInput = Omit<PersonalEvent, "id">;

export interface Feedback {
  source: string;
  externalId: string;
  action: "accepted" | "dismissed";
  topicKey: string | null;
  createdAt: string;
}

export interface OnboardingInput {
  displayName?: string | null;
  homeLat: number;
  homeLng: number;
  homeLabel: string;
  radiusKm: number;
  interests: string[];
}

export type AlertAction = "added" | "dismissed";

export interface Repo {
  getProfile(): Promise<Profile | null>;
  /** Vecchia forma (impostazioni): aggiorna solo zona, raggio, interessi e nome. */
  saveOnboarding(p: OnboardingInput): Promise<void>;
  /** Nuovo onboarding: profilo, interessi e "segui" dell'utente corrente, sostituendo quelli esistenti. */
  completeOnboarding(p: OnboardingPayload): Promise<void>;
  /** Impostazioni: aggiorna nome, cognome e data di nascita (il nome mostrato diventa il nome). */
  saveIdentity(p: { firstName: string; lastName: string; birthDate: string }): Promise<void>;
  listFollows(): Promise<Follow[]>;
  /** Duplicato (stessa categoria, nome uguale senza distinguere maiuscole): ritorna quello esistente. */
  addFollow(f: FollowInput): Promise<Follow>;
  removeFollow(id: string): Promise<void>;
  listAlertStates(): Promise<{ alertId: string; action: AlertAction }[]>;
  setAlertState(alertId: string, action: AlertAction): Promise<void>;
  listEvents(fromIso: string, toIso: string): Promise<PersonalEvent[]>;
  createEvent(e: PersonalEventInput): Promise<PersonalEvent>;
  updateEvent(id: string, e: Partial<PersonalEventInput>): Promise<PersonalEvent>;
  deleteEvent(id: string): Promise<void>;
  listFeedback(limit?: number): Promise<Feedback[]>;
  addFeedback(f: Omit<Feedback, "createdAt">): Promise<void>;
  resetFeedback(): Promise<void>;
}
