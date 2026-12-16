import { CalendarView } from "@/components/calendar/CalendarView";
import type { View } from "@/components/calendar/helpers";
import { requireRepo } from "@/lib/auth";
import { addDaysKey, localDateKey, monthGridRange, romeMidnightIso, weekStartKey } from "@/lib/dates";

export const dynamic = "force-dynamic";

const KEY = /^\d{4}-\d{2}-\d{2}$/;

export default async function CalendarPage({ searchParams }: { searchParams: Promise<{ d?: string; v?: string }> }) {
  const sp = await searchParams;
  const todayKey = localDateKey(new Date());
  const valid = (k?: string): k is string => !!k && KEY.test(k) && new Date(`${k}T00:00:00Z`).toISOString().slice(0, 10) === k;
  const anchor = valid(sp.d) ? sp.d : todayKey;
  const viewExplicit = sp.v === "week" || sp.v === "month";
  const view: View = sp.v === "month" ? "month" : "week";
  const range = view === "week" ? { from: weekStartKey(anchor), to: addDaysKey(weekStartKey(anchor), 6) } : monthGridRange(anchor);

  const repo = await requireRepo();
  const events = await repo.listEvents(romeMidnightIso(range.from), romeMidnightIso(addDaysKey(range.to, 1)));
  return <CalendarView events={events} anchor={anchor} view={view} viewExplicit={viewExplicit} todayKey={todayKey} />;
}
