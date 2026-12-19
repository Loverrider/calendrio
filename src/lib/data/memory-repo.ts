import "server-only";
import fs from "node:fs";
import path from "node:path";
import { randomUUID } from "node:crypto";
import type { Follow, FollowInput } from "@/lib/contracts";
import { safeImageUrl } from "@/lib/suggest/image-url";
import type { AlertAction, Feedback, OnboardingInput, PersonalEvent, PersonalEventInput, Profile, Repo } from "./types";

interface State {
  profile: Profile;
  events: PersonalEvent[];
  feedback: Feedback[];
  follows: Follow[];
  alertStates: { alertId: string; action: AlertAction }[];
}

const DEMO_ID = "00000000-0000-4000-8000-000000000001";
const g = globalThis as unknown as { __orbitMemState?: State };

const dataDir = () => process.env.ORBIT_MOCK_DATA_DIR || path.join(process.cwd(), ".mock-data");
const dbFile = () => path.join(dataDir(), "db.json");

function fresh(): State {
  return {
    profile: {
      id: DEMO_ID,
      displayName: "Demo",
      firstName: null,
      lastName: null,
      birthDate: null,
      homeLat: null,
      homeLng: null,
      homeLabel: null,
      radiusKm: 50,
      onboardedAt: null,
      interests: [],
    },
    events: [],
    feedback: [],
    follows: [],
    alertStates: [],
  };
}

function load(): State {
  if (g.__orbitMemState) {
    // lo stato in memoria può venire da una versione precedente del modulo (ricarica a caldo)
    g.__orbitMemState.follows ??= [];
    g.__orbitMemState.alertStates ??= [];
    return g.__orbitMemState;
  }
  let state = fresh();
  try {
    const saved = JSON.parse(fs.readFileSync(dbFile(), "utf8"));
    state = { ...state, ...saved, profile: { ...state.profile, ...saved.profile } };
  } catch {
    // nessun file o file corrotto: si riparte da zero
  }
  g.__orbitMemState = state;
  return state;
}

function persist(s: State) {
  fs.mkdirSync(dataDir(), { recursive: true });
  fs.writeFileSync(dbFile(), JSON.stringify(s, null, 2));
}

export function resetMemoryRepo() {
  g.__orbitMemState = fresh();
  persist(g.__orbitMemState);
}

/** Copia di un "segui"; i db.json salvati prima di immagine/sottotitolo/tipo ricevono i valori predefiniti. */
function withDefaults(f: Follow): Follow {
  return { ...f, imageUrl: safeImageUrl(f.imageUrl), subtitle: f.subtitle ?? null, kind: f.kind ?? "other" };
}

function addFollowTo(s: State, f: FollowInput): Follow {
  const name = f.name.trim();
  const existing = s.follows.find((x) => x.category === f.category && x.name.toLowerCase() === name.toLowerCase());
  if (existing) return existing;
  const created: Follow = {
    id: randomUUID(),
    category: f.category,
    name,
    externalId: f.externalId,
    imageUrl: f.imageUrl,
    subtitle: f.subtitle,
    kind: f.kind,
    createdAt: new Date().toISOString(),
  };
  s.follows.push(created);
  return created;
}

export function createMemoryRepo(): Repo {
  return {
    async getProfile() {
      return structuredClone(load().profile);
    },
    async saveOnboarding(p: OnboardingInput) {
      const s = load();
      s.profile = {
        ...s.profile,
        displayName: p.displayName ?? s.profile.displayName,
        homeLat: p.homeLat,
        homeLng: p.homeLng,
        homeLabel: p.homeLabel,
        radiusKm: p.radiusKm,
        onboardedAt: s.profile.onboardedAt ?? new Date().toISOString(),
        interests: [...new Set(p.interests)],
      };
      persist(s);
    },
    async completeOnboarding(p) {
      const s = load();
      s.profile = {
        ...s.profile,
        displayName: p.firstName,
        firstName: p.firstName,
        lastName: p.lastName,
        birthDate: p.birthDate,
        homeLat: p.homeLat,
        homeLng: p.homeLng,
        homeLabel: p.homeLabel,
        radiusKm: p.radiusKm,
        onboardedAt: s.profile.onboardedAt ?? new Date().toISOString(),
        interests: [...new Set(p.interests)],
      };
      s.follows = [];
      for (const f of p.follows) addFollowTo(s, f);
      persist(s);
    },
    async saveIdentity(p) {
      const s = load();
      s.profile = { ...s.profile, displayName: p.firstName, firstName: p.firstName, lastName: p.lastName, birthDate: p.birthDate };
      persist(s);
    },
    async listFollows() {
      return load().follows.map(withDefaults);
    },
    async addFollow(f) {
      const s = load();
      const r = addFollowTo(s, f);
      persist(s);
      return withDefaults(r);
    },
    async removeFollow(id) {
      const s = load();
      s.follows = s.follows.filter((f) => f.id !== id);
      persist(s);
    },
    async listAlertStates() {
      return load().alertStates.map((a) => ({ ...a }));
    },
    async setAlertState(alertId, action) {
      const s = load();
      const i = s.alertStates.findIndex((a) => a.alertId === alertId);
      if (i === -1) s.alertStates.push({ alertId, action });
      else s.alertStates[i] = { alertId, action };
      persist(s);
    },
    async listEvents(fromIso, toIso) {
      const from = Date.parse(fromIso);
      const to = Date.parse(toIso);
      return load()
        .events.filter((e) => Date.parse(e.startsAt) < to && Date.parse(e.endsAt) >= from)
        .sort((a, b) => Date.parse(a.startsAt) - Date.parse(b.startsAt))
        .map((e) => ({ ...e }));
    },
    async createEvent(e: PersonalEventInput) {
      const s = load();
      if (e.sourceExternalId && s.events.some((x) => x.source === e.source && x.sourceExternalId === e.sourceExternalId)) {
        throw new Error("Evento già presente");
      }
      const ev: PersonalEvent = { ...e, id: randomUUID() };
      s.events.push(ev);
      persist(s);
      return { ...ev };
    },
    async updateEvent(id, e) {
      const s = load();
      const i = s.events.findIndex((x) => x.id === id);
      if (i === -1) throw new Error("Evento non trovato");
      s.events[i] = { ...s.events[i], ...e, id };
      persist(s);
      return { ...s.events[i] };
    },
    async deleteEvent(id) {
      const s = load();
      s.events = s.events.filter((x) => x.id !== id);
      persist(s);
    },
    async listFeedback(limit) {
      const all = [...load().feedback].sort((a, b) => Date.parse(b.createdAt) - Date.parse(a.createdAt));
      return (limit ? all.slice(0, limit) : all).map((f) => ({ ...f }));
    },
    async addFeedback(f) {
      const s = load();
      const entry: Feedback = { ...f, createdAt: new Date().toISOString() };
      const i = s.feedback.findIndex((x) => x.source === f.source && x.externalId === f.externalId);
      if (i === -1) s.feedback.push(entry);
      else s.feedback[i] = entry;
      persist(s);
    },
    async resetFeedback() {
      const s = load();
      s.feedback = s.feedback.filter((f) => f.action !== "dismissed");
      persist(s);
    },
  };
}
