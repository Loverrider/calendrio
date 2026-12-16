"use server";
import { redirect } from "next/navigation";
import { revalidatePath } from "next/cache";
import { requireRepo } from "@/lib/auth";
import { onboardingSchema, type OnboardingFormInput } from "@/lib/schemas";

export type ActionResult = { ok: true } | { ok: false; error: string };

export async function completeOnboarding(input: OnboardingFormInput): Promise<ActionResult> {
  const parsed = onboardingSchema.safeParse(input);
  if (!parsed.success) return { ok: false, error: parsed.error.issues[0]?.message ?? "Dati non validi" };
  const repo = await requireRepo();
  await repo.saveOnboarding(parsed.data);
  revalidatePath("/", "layout");
  redirect("/");
}

export async function updateProfile(input: OnboardingFormInput): Promise<ActionResult> {
  const parsed = onboardingSchema.safeParse(input);
  if (!parsed.success) return { ok: false, error: parsed.error.issues[0]?.message ?? "Dati non validi" };
  const repo = await requireRepo();
  await repo.saveOnboarding(parsed.data);
  revalidatePath("/", "layout");
  return { ok: true };
}
