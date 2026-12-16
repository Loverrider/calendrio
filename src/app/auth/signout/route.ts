import { NextResponse, type NextRequest } from "next/server";
import { isMockMode } from "@/lib/env";

export async function POST(request: NextRequest) {
  const res = NextResponse.redirect(new URL("/login", request.url), 303);
  if (isMockMode()) {
    res.cookies.delete("orbit_demo");
    return res;
  }
  const { createClient } = await import("@/lib/supabase/server");
  const supabase = await createClient();
  await supabase.auth.signOut();
  return res;
}
