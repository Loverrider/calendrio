import fs from "node:fs";
import path from "node:path";
import { NextResponse } from "next/server";
import { isMockMode } from "@/lib/env";

export const dynamic = "force-dynamic";

/** Solo modalità mock: azzera i dati demo (usato dagli e2e). */
export async function POST() {
  if (!isMockMode()) return new NextResponse("Not found", { status: 404 });
  const { resetMemoryRepo } = await import("@/lib/data/memory-repo");
  resetMemoryRepo();
  const dir = process.env.ORBIT_MOCK_DATA_DIR || path.join(process.cwd(), ".mock-data");
  fs.rmSync(path.join(dir, "db.json"), { force: true });
  return NextResponse.json({ ok: true });
}
