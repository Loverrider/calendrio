const TZ = "Europe/Rome";
const WEEKDAYS = ["domenica", "lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato"];

export function localDateKey(d: Date | string, tz = TZ): string {
  const date = typeof d === "string" ? new Date(d) : d;
  return new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit" }).format(date);
}

function parseKey(key: string): Date {
  const [y, m, d] = key.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d));
}

function toKey(d: Date): string {
  return d.toISOString().slice(0, 10);
}

export function addDaysKey(key: string, n: number): string {
  const d = parseKey(key);
  d.setUTCDate(d.getUTCDate() + n);
  return toKey(d);
}

export function weekdayIt(key: string): string {
  return WEEKDAYS[parseKey(key).getUTCDay()];
}

export function eachDayKey(fromKey: string, toKey_: string): string[] {
  const out: string[] = [];
  for (let k = fromKey; k <= toKey_; k = addDaysKey(k, 1)) out.push(k);
  return out;
}

/** Mezzanotte Europe/Rome del giorno indicato, come ISO con offset. */
export function romeMidnightIso(key: string): string {
  for (const off of ["+01:00", "+02:00"]) {
    const d = new Date(`${key}T00:00:00${off}`);
    const hour = new Intl.DateTimeFormat("en-GB", { timeZone: TZ, hour: "2-digit", hourCycle: "h23" }).format(d);
    if (localDateKey(d) === key && hour === "00") return `${key}T00:00:00${off}`;
  }
  return `${key}T00:00:00+01:00`;
}
