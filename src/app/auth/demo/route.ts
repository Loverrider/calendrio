import { NextResponse, type NextRequest } from "next/server";
import { isMockMode } from "@/lib/env";

export async function POST(request: NextRequest) {
  if (!isMockMode()) return new NextResponse("Non disponibile", { status: 404 });
  const res = NextResponse.redirect(new URL("/", request.url), 303);
  res.cookies.set("orbit_demo", "1", { path: "/", httpOnly: true, sameSite: "lax" });
  return res;
}
