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

function romeParts(d: Date): { key: string; hm: string } {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: TZ,
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).format(d);
  return { key: localDateKey(d), hm: parts };
}

/** 'HH:mm' di un istante in Europe/Rome. */
export function romeTime(d: Date | string): string {
  return romeParts(typeof d === "string" ? new Date(d) : d).hm;
}

/**
 * Data locale Europe/Rome + ora 'HH:mm' -> ISO con offset corretto (+01:00 / +02:00).
 * Per orari inesistenti (salto all'ora legale) si usa l'offset invernale.
 */
export function romeDateTimeToIso(dateKey: string, hm: string): string {
  // in caso di ora ambigua (fine ora legale) vince la prima occorrenza (+02:00)
  for (const off of ["+02:00", "+01:00"]) {
    const d = new Date(`${dateKey}T${hm}:00${off}`);
    if (Number.isNaN(d.getTime())) continue;
    const p = romeParts(d);
    if (p.key === dateKey && p.hm === hm) return `${dateKey}T${hm}:00${off}`;
  }
  return `${dateKey}T${hm}:00+01:00`;
}

/** Lunedì della settimana che contiene la data. */
export function weekStartKey(key: string): string {
  const dow = parseKey(key).getUTCDay(); // 0 = domenica
  return addDaysKey(key, -((dow + 6) % 7));
}

/** Primo giorno del mese, spostato di n mesi. */
export function addMonthsKey(key: string, n: number): string {
  const d = parseKey(key);
  return toKey(new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + n, 1)));
}

/** Griglia di settimane intere (lun-dom) che copre il mese della data. */
export function monthGridRange(key: string): { from: string; to: string } {
  const first = addMonthsKey(key, 0);
  const last = addDaysKey(addMonthsKey(key, 1), -1);
  return { from: weekStartKey(first), to: addDaysKey(weekStartKey(last), 6) };
}

const fmt = (opts: Intl.DateTimeFormatOptions, key: string) =>
  new Intl.DateTimeFormat("it-IT", { timeZone: "UTC", ...opts }).format(parseKey(key));

export const dayOfMonth = (key: string) => parseKey(key).getUTCDate();
export const monthKeyOf = (key: string) => key.slice(0, 7);
export const monthTitle = (key: string) => fmt({ month: "long", year: "numeric" }, key);
export const longDayLabel = (key: string) => fmt({ weekday: "long", day: "numeric", month: "long" }, key);
export const shortWeekday = (key: string) => fmt({ weekday: "short" }, key).replace(".", "");

export function weekRangeTitle(fromKey: string): string {
  const toK = addDaysKey(fromKey, 6);
  const a = parseKey(fromKey);
  const b = parseKey(toK);
  if (a.getUTCMonth() === b.getUTCMonth()) {
    return `${a.getUTCDate()} – ${fmt({ day: "numeric", month: "long", year: "numeric" }, toK)}`;
  }
  const sameYear = a.getUTCFullYear() === b.getUTCFullYear();
  const left = fmt(sameYear ? { day: "numeric", month: "short" } : { day: "numeric", month: "short", year: "numeric" }, fromKey);
  return `${left.replace(".", "")} – ${fmt({ day: "numeric", month: "short", year: "numeric" }, toK).replace(".", "")}`;
}

export function longDateTime(iso: string, allDay: boolean): string {
  const d = new Date(iso);
  const date = new Intl.DateTimeFormat("it-IT", { timeZone: TZ, weekday: "long", day: "numeric", month: "long" }).format(d);
  return allDay ? date : `${date} · ${romeTime(d)}`;
}
