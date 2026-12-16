import { eachDayKey, localDateKey, weekdayIt } from "@/lib/dates";
import type { ExternalEvent } from "@/lib/events/types";
import type { Feedback, PersonalEvent, Profile } from "@/lib/data/types";
import { parentKey, topicLabel } from "@/lib/topics";

export interface Suggestion extends ExternalEvent {
  score: number;
  distanceKm: number;
  reason: string;
  primaryTopic: string | null;
  freeDay: boolean;
}
export type DensityLevel = "high" | "normal" | "low" | "paused";
export interface Density {
  level: DensityLevel;
  perDay: number;
  dismissRate: number;
  sampleSize: number;
}

const DAY_MS = 86_400_000;

export function haversineKm(aLat: number, aLng: number, bLat: number, bLng: number): number {
  const R = 6371;
  const rad = (x: number) => (x * Math.PI) / 180;
  const dLat = rad(bLat - aLat);
  const dLng = rad(bLng - aLng);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(aLat)) * Math.cos(rad(bLat)) * Math.sin(dLng / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(h)));
}

const ageDays = (f: Feedback, now: Date) => Math.max(0, (now.getTime() - Date.parse(f.createdAt)) / DAY_MS);

export function computeDensity(feedback: Feedback[], now: Date): Density {
  const recent = [...feedback].sort((a, b) => Date.parse(b.createdAt) - Date.parse(a.createdAt)).slice(0, 20);
  let total = 0;
  let dismissed = 0;
  for (const f of recent) {
    const w = Math.exp(-ageDays(f, now) / 30);
    total += w;
    if (f.action === "dismissed") dismissed += w;
  }
  const dismissRate = total > 0 ? dismissed / total : 0;
  const sampleSize = feedback.length;
  if (sampleSize < 5) return { level: "high", perDay: 2, dismissRate, sampleSize };
  if (dismissRate < 0.3) return { level: "high", perDay: 2, dismissRate, sampleSize };
  if (dismissRate < 0.6) return { level: "normal", perDay: 1, dismissRate, sampleSize };
  if (dismissRate < 0.85) return { level: "low", perDay: 1 / 3, dismissRate, sampleSize };
  return { level: "paused", perDay: 0, dismissRate, sampleSize };
}

export function topicMultipliers(feedback: Feedback[], now: Date): Record<string, number> {
  const acc = new Map<string, { d: number; a: number }>();
  for (const f of feedback) {
    if (!f.topicKey) continue;
    const age = ageDays(f, now);
    if (age > 60) continue;
    const w = Math.exp(-age / 30);
    const keys = [f.topicKey];
    const p = parentKey(f.topicKey);
    if (p) keys.push(p);
    for (const k of keys) {
      const e = acc.get(k) ?? { d: 0, a: 0 };
      if (f.action === "dismissed") e.d += w;
      else e.a += w;
      acc.set(k, e);
    }
  }
  const out: Record<string, number> = {};
  for (const [k, { d, a }] of acc) out[k] = Math.min(1, Math.max(0.3, 1 - 0.15 * d + 0.1 * a));
  return out;
}

function matchInterest(topicKeys: string[], interests: string[]): { interest: number; primary: string | null } {
  const exact = topicKeys.filter((k) => interests.includes(k));
  if (exact.length) {
    exact.sort((a, b) => b.split(".").length - a.split(".").length);
    return { interest: 1, primary: exact[0] };
  }
  const roots = new Set(topicKeys.map((k) => k.split(".")[0]));
  const interestRoots = interests.map((i) => i.split(".")[0]);
  const hit = [...roots].find((r) => interestRoots.includes(r));
  if (hit) return { interest: 0.5, primary: interests.find((i) => i.split(".")[0] === hit) ?? hit };
  return { interest: 0, primary: null };
}

function busyDates(personal: PersonalEvent[]): Set<string> {
  const s = new Set<string>();
  for (const p of personal) {
    const a = localDateKey(p.startsAt);
    const endMs = Date.parse(p.endsAt);
    // un evento che termina esattamente a mezzanotte non occupa il giorno dopo
    const b = endMs > Date.parse(p.startsAt) ? localDateKey(new Date(endMs - 1)) : a;
    for (const k of eachDayKey(a, b < a ? a : b)) s.add(k);
  }
  return s;
}

export function rankSuggestions(input: {
  events: ExternalEvent[];
  profile: Profile;
  personalEvents: PersonalEvent[];
  feedback: Feedback[];
  now: Date;
  fromKey: string;
  toKey: string;
}): { days: Record<string, Suggestion[]>; density: Density } {
  const { events, profile, personalEvents, feedback, now, fromKey, toKey } = input;
  const density = computeDensity(feedback, now);
  const days: Record<string, Suggestion[]> = {};
  for (const k of eachDayKey(fromKey, toKey)) days[k] = [];
  if (density.level === "paused" || profile.homeLat === null || profile.homeLng === null) return { days, density };

  const mult = topicMultipliers(feedback, now);
  const busy = busyDates(personalEvents);
  const seen = new Set<string>();
  for (const f of feedback) seen.add(`${f.source}|${f.externalId}`);
  for (const p of personalEvents) if (p.source && p.sourceExternalId) seen.add(`${p.source}|${p.sourceExternalId}`);
  const radius = Math.max(1, profile.radiusKm);

  const perDay = new Map<string, Suggestion[]>();
  for (const e of events) {
    if (e.localDate < fromKey || e.localDate > toKey || !(e.localDate in days)) continue;
    if (!e.allDay && Date.parse(e.startsAt) < now.getTime()) continue;
    if (seen.has(`${e.source}|${e.id}`)) continue;
    const dist = haversineKm(profile.homeLat, profile.homeLng, e.lat, e.lng);
    if (dist > radius) continue;
    const { interest, primary } = matchInterest(e.topicKeys, profile.interests);
    if (interest === 0) continue;
    const proximity = Math.max(0, 1 - dist / radius);
    const freeDay = !busy.has(e.localDate);
    const matched = new Set<string>();
    for (const k of e.topicKeys) {
      matched.add(k);
      const p = parentKey(k);
      if (p) matched.add(p);
    }
    const best = Math.max(...[...matched].map((k) => mult[k] ?? 1), 0);
    const m = matched.size ? best : 1;
    const score = (0.5 * interest + 0.3 * proximity + 0.2 * (freeDay ? 1 : 0)) * m;
    const label = primary ? topicLabel(primary) : "Evento";
    const reason =
      `${label} · ${dist < 1 ? "<1" : Math.round(dist)} km` + (freeDay ? ` · ${weekdayIt(e.localDate)} libero` : "");
    const s: Suggestion = { ...e, score, distanceKm: dist, reason, primaryTopic: primary, freeDay };
    const list = perDay.get(e.localDate) ?? [];
    list.push(s);
    perDay.set(e.localDate, list);
  }
  const cmp = (a: Suggestion, b: Suggestion) => b.score - a.score || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
  for (const list of perDay.values()) list.sort(cmp);

  if (density.perDay >= 1) {
    for (const [k, list] of perDay) days[k] = list.slice(0, density.perDay);
  } else {
    const bests = [...perDay.entries()].map(([k, l]) => ({ k, s: l[0] }));
    bests.sort((a, b) => cmp(a.s, b.s));
    const picked: string[] = [];
    for (const { k, s } of bests) {
      if (picked.some((p) => Math.abs(Date.parse(p) - Date.parse(k)) < 3 * DAY_MS)) continue;
      picked.push(k);
      days[k] = [s];
    }
  }
  return { days, density };
}

