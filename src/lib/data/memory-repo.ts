import "server-only";
import fs from "node:fs";
import path from "node:path";
import { randomUUID } from "node:crypto";
import type { Feedback, OnboardingInput, PersonalEvent, PersonalEventInput, Profile, Repo } from "./types";

interface State {
  profile: Profile;
  events: PersonalEvent[];
  feedback: Feedback[];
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
      homeLat: null,
      homeLng: null,
      homeLabel: null,
      radiusKm: 50,
      onboardedAt: null,
      interests: [],
    },
    events: [],
    feedback: [],
  };
}

function load(): State {
  if (g.__orbitMemState) return g.__orbitMemState;
  let state = fresh();
  try {
    state = { ...state, ...JSON.parse(fs.readFileSync(dbFile(), "utf8")) };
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
