export interface Profile {
  id: string;
  displayName: string | null;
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

export interface Repo {
  getProfile(): Promise<Profile | null>;
  saveOnboarding(p: OnboardingInput): Promise<void>;
  listEvents(fromIso: string, toIso: string): Promise<PersonalEvent[]>;
  createEvent(e: PersonalEventInput): Promise<PersonalEvent>;
  updateEvent(id: string, e: Partial<PersonalEventInput>): Promise<PersonalEvent>;
  deleteEvent(id: string): Promise<void>;
  listFeedback(limit?: number): Promise<Feedback[]>;
  addFeedback(f: Omit<Feedback, "createdAt">): Promise<void>;
  resetFeedback(): Promise<void>;
}
