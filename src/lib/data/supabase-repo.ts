import "server-only";
import type { SupabaseClient } from "@supabase/supabase-js";
import type { Follow, FollowInput } from "@/lib/contracts";
import { safeImageUrl } from "@/lib/suggest/image-url";
import type { AlertAction, Feedback, OnboardingInput, PersonalEvent, PersonalEventInput, Profile, Repo } from "./types";

/* eslint-disable @typescript-eslint/no-explicit-any */
const ok = <T>(r: { data: T; error: { message: string } | null }): T => {
  if (r.error) throw new Error(r.error.message);
  return r.data;
};

const toEvent = (r: any): PersonalEvent => ({
  id: r.id,
  title: r.title,
  notes: r.notes,
  startsAt: r.starts_at,
  endsAt: r.ends_at,
  allDay: r.all_day,
  location: r.location,
  color: r.color,
  source: r.source,
  sourceExternalId: r.source_external_id,
});

const toFollow = (r: any): Follow => ({
  id: r.id,
  category: r.category,
  name: r.name,
  externalId: r.external_id,
  imageUrl: safeImageUrl(r.image_url),
  subtitle: r.subtitle ?? null,
  kind: r.kind ?? "other",
  createdAt: r.created_at,
});

const followRow = (f: FollowInput) => ({
  category: f.category,
  name: f.name,
  external_id: f.externalId,
  image_url: f.imageUrl,
  subtitle: f.subtitle,
  kind: f.kind,
});

const fromEvent = (e: Partial<PersonalEventInput>) => {
  const o: Record<string, unknown> = {};
  if (e.title !== undefined) o.title = e.title;
  if (e.notes !== undefined) o.notes = e.notes;
  if (e.startsAt !== undefined) o.starts_at = e.startsAt;
  if (e.endsAt !== undefined) o.ends_at = e.endsAt;
  if (e.allDay !== undefined) o.all_day = e.allDay;
  if (e.location !== undefined) o.location = e.location;
  if (e.color !== undefined) o.color = e.color;
  if (e.source !== undefined) o.source = e.source;
  if (e.sourceExternalId !== undefined) o.source_external_id = e.sourceExternalId;
  return o;
};

export function createSupabaseRepo(supabase: SupabaseClient): Repo {
  async function userId(): Promise<string> {
    const { data, error } = await supabase.auth.getUser();
    if (error || !data.user) throw new Error("Non autenticato");
    return data.user.id;
  }

  return {
    async getProfile(): Promise<Profile | null> {
      const uid = await userId();
      const p: any = ok(await supabase.from("profiles").select("*").eq("id", uid).maybeSingle());
      if (!p) return null;
      const ints: any[] = ok(await supabase.from("user_interests").select("topic_key").eq("user_id", uid)) ?? [];
      return {
        id: p.id,
        displayName: p.display_name,
        firstName: p.first_name ?? null,
        lastName: p.last_name ?? null,
        birthDate: p.birth_date ?? null,
        homeLat: p.home_lat,
        homeLng: p.home_lng,
        homeLabel: p.home_label,
        radiusKm: p.radius_km,
        onboardedAt: p.onboarded_at,
        interests: ints.map((i) => i.topic_key),
      };
    },
    async saveOnboarding(p: OnboardingInput) {
      const uid = await userId();
      const existing: any = ok(await supabase.from("profiles").select("onboarded_at").eq("id", uid).maybeSingle());
      const row: Record<string, unknown> = {
        id: uid,
        home_lat: p.homeLat,
        home_lng: p.homeLng,
        home_label: p.homeLabel,
        radius_km: p.radiusKm,
        onboarded_at: existing?.onboarded_at ?? new Date().toISOString(),
      };
      if (p.displayName !== undefined && p.displayName !== null) row.display_name = p.displayName;
      ok(await supabase.from("profiles").upsert(row));
      ok(await supabase.from("user_interests").delete().eq("user_id", uid));
      const keys = [...new Set(p.interests)];
      if (keys.length) {
        ok(await supabase.from("user_interests").insert(keys.map((k) => ({ user_id: uid, topic_key: k }))));
      }
    },
    async completeOnboarding(p) {
      const uid = await userId();
      const existing: any = ok(await supabase.from("profiles").select("onboarded_at").eq("id", uid).maybeSingle());
      ok(
        await supabase.from("profiles").upsert({
          id: uid,
          display_name: p.firstName,
          first_name: p.firstName,
          last_name: p.lastName,
          birth_date: p.birthDate,
          home_lat: p.homeLat,
          home_lng: p.homeLng,
          home_label: p.homeLabel,
          radius_km: p.radiusKm,
          onboarded_at: existing?.onboarded_at ?? new Date().toISOString(),
        }),
      );
      ok(await supabase.from("user_interests").delete().eq("user_id", uid));
      const keys = [...new Set(p.interests)];
      if (keys.length) {
        ok(await supabase.from("user_interests").insert(keys.map((k) => ({ user_id: uid, topic_key: k }))));
      }
      ok(await supabase.from("follows").delete().eq("user_id", uid));
      if (p.follows.length) {
        ok(
          await supabase
            .from("follows")
            .insert(p.follows.map((f) => ({ user_id: uid, ...followRow(f) }))),
        );
      }
    },
    async saveIdentity(p) {
      const uid = await userId();
      ok(
        await supabase
          .from("profiles")
          .update({ display_name: p.firstName, first_name: p.firstName, last_name: p.lastName, birth_date: p.birthDate })
          .eq("id", uid),
      );
    },
    async listFollows() {
      const rows: any[] = ok(await supabase.from("follows").select("*").order("created_at")) ?? [];
      return rows.map(toFollow);
    },
    async addFollow(f: FollowInput) {
      const name = f.name.trim();
      const find = async (): Promise<Follow | null> => {
        const rows: any[] = ok(await supabase.from("follows").select("*").eq("category", f.category)) ?? [];
        const hit = rows.find((r) => String(r.name).toLowerCase() === name.toLowerCase());
        return hit ? toFollow(hit) : null;
      };
      const existing = await find();
      if (existing) return existing;
      const res = await supabase
        .from("follows")
        .insert({ user_id: await userId(), ...followRow({ ...f, name }) })
        .select()
        .single();
      if (res.error) {
        // inserimento concorrente dello stesso nome (indice univoco)
        if ((res.error as { code?: string }).code === "23505") {
          const again = await find();
          if (again) return again;
        }
        throw new Error(res.error.message);
      }
      return toFollow(res.data);
    },
    async removeFollow(id) {
      ok(await supabase.from("follows").delete().eq("id", id));
    },
    async listAlertStates() {
      const rows: any[] = ok(await supabase.from("alert_states").select("alert_id, action")) ?? [];
      return rows.map((r) => ({ alertId: r.alert_id as string, action: r.action as AlertAction }));
    },
    async setAlertState(alertId, action) {
      ok(
        await supabase
          .from("alert_states")
          .upsert({ user_id: await userId(), alert_id: alertId, action, created_at: new Date().toISOString() }, { onConflict: "user_id,alert_id" }),
      );
    },
    async listEvents(fromIso, toIso) {
      const rows: any[] = ok(
        await supabase
          .from("personal_events")
          .select("*")
          .lt("starts_at", toIso)
          .gte("ends_at", fromIso)
          .order("starts_at"),
      ) ?? [];
      return rows.map(toEvent);
    },
    async createEvent(e) {
      return toEvent(ok(await supabase.from("personal_events").insert(fromEvent(e)).select().single()));
    },
    async updateEvent(id, e) {
      return toEvent(ok(await supabase.from("personal_events").update(fromEvent(e)).eq("id", id).select().single()));
    },
    async deleteEvent(id) {
      ok(await supabase.from("personal_events").delete().eq("id", id));
    },
    async listFeedback(limit = 200): Promise<Feedback[]> {
      const rows: any[] = ok(
        await supabase.from("suggestion_feedback").select("*").order("created_at", { ascending: false }).limit(limit),
      ) ?? [];
      return rows.map((r) => ({
        source: r.source,
        externalId: r.external_id,
        action: r.action,
        topicKey: r.topic_key,
        createdAt: r.created_at,
      }));
    },
    async addFeedback(f) {
      ok(
        await supabase.from("suggestion_feedback").upsert(
          {
            user_id: await userId(),
            source: f.source,
            external_id: f.externalId,
            action: f.action,
            topic_key: f.topicKey,
            created_at: new Date().toISOString(),
          },
          { onConflict: "user_id,source,external_id" },
        ),
      );
    },
    async resetFeedback() {
      ok(await supabase.from("suggestion_feedback").delete().eq("action", "dismissed").eq("user_id", await userId()));
    },
  };
}
