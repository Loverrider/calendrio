import { NextResponse, type NextRequest } from "next/server";
import { isMockMode } from "@/lib/env";
import { updateSession } from "@/lib/supabase/middleware";

const PUBLIC_PREFIXES = ["/login", "/auth/", "/icons/", "/api/health"];
const PUBLIC_EXACT = ["/manifest.webmanifest", "/sw.js", "/favicon.ico"];

function isPublic(pathname: string) {
  return PUBLIC_EXACT.includes(pathname) || PUBLIC_PREFIXES.some((p) => pathname === p.replace(/\/$/, "") || pathname.startsWith(p));
}

export async function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl;
  const toLogin = () => NextResponse.redirect(new URL("/login", request.url));

  if (isMockMode()) {
    if (isPublic(pathname) || pathname === "/api/dev/reset") return NextResponse.next();
    return request.cookies.get("orbit_demo")?.value === "1" ? NextResponse.next() : toLogin();
  }

  const { response, user } = await updateSession(request);
  if (isPublic(pathname)) return response;
  if (!user) return toLogin();
  return response;
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|.*\\.(?:svg|png|jpg|jpeg|gif|webp|ico|js|css|woff2?)$).*)"],
};
